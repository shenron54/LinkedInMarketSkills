"""Durable market skills pipeline."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import timedelta

from pydantic_ai.durable_exec.temporal import PydanticAIWorkflow
from temporalio import workflow
from temporalio.exceptions import ActivityError

from linkedin_market_skills.models import (
    CreateMarketRunParams,
    FetchJobsActivityInput,
    MarketSkillsReport,
    MarketWorkflowInput,
)

with workflow.unsafe.imports_passed_through():
    from linkedin_market_skills.agents.bundle import (
        temporal_apply_ranker,
        temporal_market_report,
        temporal_skill_extraction_batch,
        temporal_skill_normalize,
    )
    from linkedin_market_skills.activities.market import (
        build_apply_context,
        create_market_run_activity,
        fetch_jobs_activity,
        get_extraction_batch,
        mark_run_status,
        persist_extraction_batch,
        record_temporal_workflow_id,
        save_apply_leads,
        save_market_report,
        upsert_job_postings,
    )

_BATCH = 5


@workflow.defn
class MarketSkillsWorkflow(PydanticAIWorkflow):
    __pydantic_ai_agents__ = [
        temporal_skill_extraction_batch,
        temporal_skill_normalize,
        temporal_market_report,
        temporal_apply_ranker,
    ]

    @workflow.run
    async def run(self, inp: MarketWorkflowInput) -> str:
        run_id: str | None = inp.market_run_id
        if not run_id:
            run_id = await workflow.execute_activity(
                create_market_run_activity,
                CreateMarketRunParams(
                    title_search=inp.title_search,
                    location_search=inp.location_search,
                    max_jobs=inp.max_jobs,
                    time_range=inp.time_range,
                    include_ai=inp.include_ai,
                ),
                start_to_close_timeout=timedelta(seconds=30),
            )

        wf_id = workflow.info().workflow_id
        await workflow.execute_activity(
            record_temporal_workflow_id,
            args=[run_id, wf_id],
            start_to_close_timeout=timedelta(seconds=30),
        )

        await workflow.execute_activity(
            mark_run_status,
            args=[run_id, "running", None],
            start_to_close_timeout=timedelta(seconds=30),
        )
        try:
            fetch_inp = FetchJobsActivityInput(
                title_search=inp.title_search,
                location_search=inp.location_search,
                max_jobs=inp.max_jobs,
                time_range=inp.time_range,
                include_ai=inp.include_ai,
            )
            raw = await workflow.execute_activity(
                fetch_jobs_activity,
                fetch_inp,
                start_to_close_timeout=timedelta(minutes=30),
                schedule_to_close_timeout=timedelta(hours=2),
            )
            inserted = await workflow.execute_activity(
                upsert_job_postings,
                args=[run_id, raw],
                start_to_close_timeout=timedelta(minutes=10),
            )

            if inserted == 0:
                report = MarketSkillsReport(
                    executive_summary="No new job postings were returned for this query window.",
                    top_skills=[],
                    methodology_note="Empty result set from jobs provider.",
                )
                await workflow.execute_activity(
                    save_market_report,
                    args=[run_id, report.model_dump()],
                    start_to_close_timeout=timedelta(seconds=60),
                )
                await workflow.execute_activity(
                    mark_run_status,
                    args=[run_id, "completed", None],
                    start_to_close_timeout=timedelta(seconds=30),
                )
                return run_id

            counter: dict[str, int] = {}
            examples: dict[str, set[str]] = defaultdict(set)

            offset = 0
            while True:
                batch = await workflow.execute_activity(
                    get_extraction_batch,
                    args=[run_id, offset, _BATCH],
                    start_to_close_timeout=timedelta(minutes=2),
                )
                if not batch.jobs:
                    break

                extraction = await temporal_skill_extraction_batch.run(batch.model_dump_json())
                await workflow.execute_activity(
                    persist_extraction_batch,
                    args=[run_id, extraction.output.model_dump()],
                    start_to_close_timeout=timedelta(minutes=2),
                )

                job_title = {j.job_id: j.title for j in batch.jobs}
                for row in extraction.output.jobs:
                    title = job_title.get(row.job_id, "")
                    for s in row.skills:
                        key = s.strip()
                        if not key:
                            continue
                        counter[key] = counter.get(key, 0) + 1
                        if title:
                            examples[key].add(title)

                offset += _BATCH

            top_raw = sorted(counter.items(), key=lambda x: (-x[1], x[0]))[:200]
            normalization_payload = json.dumps(
                [{"skill": k, "count": v, "examples": sorted(examples[k])[:5]} for k, v in top_raw],
                ensure_ascii=False,
            )
            norm = await temporal_skill_normalize.run(normalization_payload)

            canon_counts: dict[str, int] = defaultdict(int)
            canon_examples: dict[str, set[str]] = defaultdict(set)
            assigned_raw: set[str] = set()

            for c in norm.output.skills:
                canon = c.canonical.strip()
                bucket = 0
                ex: set[str] = set()
                for r in c.merged_from:
                    rk = r.strip()
                    assigned_raw.add(rk)
                    bucket += counter.get(rk, 0)
                    ex.update(examples.get(rk, []))
                canon_counts[canon] += bucket
                canon_examples[canon].update(ex)

            for raw, cnt in counter.items():
                rk = raw.strip()
                if rk in assigned_raw:
                    continue
                canon_counts[rk] += cnt
                canon_examples[rk].update(examples[raw])

            ranked = sorted(canon_counts.items(), key=lambda x: (-x[1], x[0]))[:40]
            report_payload = json.dumps(
                {
                    "query_title": inp.title_search,
                    "query_location": inp.location_search,
                    "skills": [
                        {
                            "skill": k,
                            "job_count": v,
                            "examples": sorted(canon_examples[k])[:5],
                        }
                        for k, v in ranked
                    ],
                },
                ensure_ascii=False,
            )
            rep = await temporal_market_report.run(report_payload)

            apply_ctx = await workflow.execute_activity(
                build_apply_context,
                args=[run_id],
                start_to_close_timeout=timedelta(minutes=2),
            )
            apply_prompt = json.dumps(
                {
                    "target_title": inp.title_search,
                    "target_location": inp.location_search,
                    "jobs": json.loads(apply_ctx),
                },
                ensure_ascii=False,
            )
            leads = await temporal_apply_ranker.run(apply_prompt)

            await workflow.execute_activity(
                save_market_report,
                args=[run_id, rep.output.model_dump()],
                start_to_close_timeout=timedelta(minutes=1),
            )
            await workflow.execute_activity(
                save_apply_leads,
                args=[run_id, leads.output.model_dump()],
                start_to_close_timeout=timedelta(minutes=1),
            )
            await workflow.execute_activity(
                mark_run_status,
                args=[run_id, "completed", None],
                start_to_close_timeout=timedelta(seconds=30),
            )
            return run_id
        except ActivityError as e:
            rid = run_id or inp.market_run_id
            if rid:
                await workflow.execute_activity(
                    mark_run_status,
                    args=[rid, "failed", str(e)],
                    start_to_close_timeout=timedelta(seconds=30),
                )
            raise
        except Exception as e:  # noqa: BLE001
            rid = run_id or inp.market_run_id
            if rid:
                await workflow.execute_activity(
                    mark_run_status,
                    args=[rid, "failed", repr(e)],
                    start_to_close_timeout=timedelta(seconds=30),
                )
            raise
