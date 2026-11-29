# Architecture

## Local-first decisions

- Python is the system-of-record for orchestration and agent contracts.
- The manager maps a recognized intent to an application-owned weekly plan. The default uses the offline classifier. Optional model assistance uses a structured REST boundary for Ollama, OpenAI, Anthropic, Gemini, compatible endpoints and simulated testing. The existing OpenAI Agents SDK intent adapter remains available separately.
- A per-execution token ledger bounds model calls. Models see scoped aggregate projections and return one allowed choice. Reporting renders approved evidence templates, and the model-assisted Reviewer may withhold advisory findings. The deterministic workflow and review still establish the report figures.
- The CLI loads a bounded JSON snapshot selected explicitly by the operator and creates a local principal. Docker is an optional packaging path. The FastAPI health interface remains an optional compatibility surface.
- MCP wraps the same workflow boundary as the CLI and runs over local stdio. It loads a bounded snapshot set at startup and accepts source IDs rather than file paths.
- The data hub runs registered read-only adapters before orchestration. A common schema validates identity, dates, currency and typed metrics. Blocking quality findings prevent promotion into the weekly snapshot. The Data Agent delivers the validated snapshot with physical citations to the existing workers. The reviewer independently checks both figures and citations.
- Execution state remains in memory. Use SQLite when persistence is added for local workflows, with PostgreSQL retained as an optional backend for adopters who need a shared store.
- Web hosting, Next.js, subscriptions, and payments are outside the local-first roadmap. The preceding commercial roadmap did not have implementations for them.
- The runtime registry maps agent IDs to planners or workers. New trusted workers and plans can be registered without scheduler changes. Workers receive only their scoped request and the declared dependencies' results.
- The engine verifies immutable tenant and task IDs plus the registered agent ID before accepting a worker result.
- Automatic retries handle explicit transient failures and timeouts. Bounded review corrections rerun the draft and reviewer while reusing upstream results. An approval gate pauses the run and retains completed results. These checkpoints, idempotency keys and audit events live in one process and are lost at process restart.

## Logical flow

```mermaid
flowchart LR
    Request --> Manager
    Manager --> Data
    Data --> Sales & Finance & Marketing
    Sales & Finance & Marketing --> Draft
    Data --> Reviewer
    Draft --> Reviewer
    Reviewer -->|Verified| Report
    Reviewer -->|Bounded correction| Draft
    Reviewer -->|Limit exhausted| Failed
    Request -->|CLI or stdio Power BI tools| PowerBI["Power BI Agent"]
    Control["Operator-owned CSVs and independent daily sales counts"] --> PowerBI
    PowerBI -->|Complete common ISO week| Manager
    Reviewer -->|Verified weekly reference| PowerBI
    PowerBI -->|Reviewed local artifacts| PBIP["PBIP, PBIR, TMDL and DAX"]
```

An optional human gate precedes draft generation. It authorizes the step, including bounded corrections. Independent steps run in bounded batches on one event loop. The overall deadline includes time spent waiting for approval. FastAPI retains its foundational read-only surface.

The reviewer checks the draft against the scoped input snapshot, validates report shape, checks period and currency, and reconciles integer halala amounts. With CLI input, verification is against the selected file, whose source ID is supplied by its author. Audit events contain trusted execution identifiers, step status, duration, fixed error/finding codes, and token/cost counters.

## Report publication

The workflow and deterministic reviewer produce the authoritative counts and source citations. The optional document layer freezes those approved values, builds a bilingual view and feeds format-specific renderers. Office charts use editable native datasets. A separate verifier reopens each candidate, then the publisher re-reads the staged bytes and creates the final file exclusively inside the operator's directory. CLI and stdio MCP share the same catalog and approval gate.

The catalog allows one renderer at a time. A canceled caller releases the slot after the background render finishes and has no publication side effect. The model transport and connector boundary limit streamed bytes before parsing. [Observed release compatibility](docs/RELEASE-QA.md)

## ملخص المعمارية

تقرأ واجهة الطرفية ملفًا محليًا محددًا وتُنشئ هوية تنفيذ محلية، ثم يوجّه المدير الوكلاء وفق الاعتماديات والحدود الحالية. يتحقق المراجع من اتساق التقرير مع لقطة البيانات المختارة. تبقى حالة التنفيذ في الذاكرة. يستخدم خادم MCP واجهة المحرك نفسها عبر `stdio` ويقصر القراءة على مصادر الإقلاع المحددة. يُضاف SQLite عند الحاجة إلى حفظ الحالة، ويظل PostgreSQL خيارًا للتشغيل المشترك.

يمكن تفعيل الذكاء الاختياري عبر ملف إعداد المشغّل. يقبل المحرك اختيارات منظمة ومحددة فقط، ويولّد الملاحظات من مؤشرات تحقق منها المراجع البرمجي.

تفحص طبقة التصدير محتوى كل ملف قبل حفظه في مجلد المشغّل. يحجز الطلب الملغى خانة التصدير حتى ينتهي عمله في الخلفية، ولا يُنشر ملفه.
