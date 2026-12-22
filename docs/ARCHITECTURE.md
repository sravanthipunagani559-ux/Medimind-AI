# Agent architecture

The application uses a `StateGraph` in `backend/agents/workflow.py`.

```text
User Input
  -> User Input Agent
  -> Main Orchestrator Agent
  -> intent classification
  -> specialist selection
  -> confirmation check
  -> pending action or direct response
  -> Response Agent
  -> final UI response
```

Session-specific state is supplied with each chat request and includes the message, bounded recent chat history, intent, selected agent, pending action, and agent activity. The LangGraph package is optional: the source has a deterministic graph fallback if it is unavailable, while the demo remains fully runnable.

Main specialist routes:

- Medicine Reminder Agent
- Medical Report Analyzer Agent
- Appointment Assistant Agent
- Personal Health Tracking Agent
- Health Information Agent

## Voice, review, and privacy boundaries

Voice capture/playback is a browser feature using Web Speech APIs. English, Telugu, and Tanglish select speech locales and the response language; only recognized text enters the existing chat API. Browser speech recognition may use a vendor service, so the interface warns against speaking identifiable patient information.

Report review flags use explicit critical/uncertainty language or insufficient extracted text. A request enters a local synthetic demo queue only; it is not delivered to a clinician and the heuristic is not clinical triage.

Appointment creation checks doctor availability, existing bookings, and short-lived pending reservations. Approval checks again, with a partial unique database index as the final double-booking guard. Authenticated API access records method, route template, response status, and timestamp without request bodies or credentials.

## Dataset analytics and roles

Users receive the `patient` role by default; registration cannot select a role. A local operator assigns `analyst` or `admin` through the role-management command. The patient view returns only total records and aggregate age bands; analyst/admin users may access additional aggregate metrics. The endpoint never returns patient rows or identifiers, and small groups in extended analytics are suppressed with complementary suppression.

`Datasets/medical_data.csv` was matched byte-for-byte to Kaggle's [Synthetic Healthcare Dataset](https://www.kaggle.com/datasets/divyabhavana/synthetic-healthcare-dataset), version 1 (SHA-256 `d45c034b7a010959a43630780697b7e6a094a727a1a9bbe0f539e56c2411b293`). Kaggle describes it as synthetic/fictitious; this publisher claim is not an independent audit. The dataset page lists the Database Contents License (DbCL) 1.0 and links the database to the Open Database License (ODbL) 1.0. The API checks the import manifest against that source hash and row count, provides aggregate results by default to analysts/admins, and includes source/license attribution. Set `MEDIMIND_DATASET_PROVENANCE_VERIFIED=0` to disable these charts. Individual health records and audit entries remain user-scoped.
