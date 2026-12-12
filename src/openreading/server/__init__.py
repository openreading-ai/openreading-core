"""Expose the local HTTP process started by ``openreading serve``.

``POST /v1/parse`` accepts the vendored request schema and returns the vendored response schema.
A null backend resolves ``policy.backends`` from ``openreading.yaml``, then falls back to
``pymupdf``. A named backend runs directly after API key scope checks. Strategy identifiers run
through ``openreading.strategies``. The provider profiles in that file's ``providers:`` block
become backend ids once, at startup. Each app keeps its own profiles, including an empty set,
and passes them to its batch workers. A profile's endpoint comes from the file only, so a request
naming ``backend.runtime.endpoint`` is refused for a profile as for every backend.

``GET /v1/backends`` reports readiness without contacting providers. When a dotenv setting
blocks lookup of a required saved credential, its row names that setting in ``keychain_blocked_by``.
``POST /v1/route`` returns a router plan without executing it. ``POST /v1/compare`` compares
existing responses. ``POST /v1/batch`` accepts explicit document objects plus four shared request
fields: outputs, extraction schema, features, and pages. Batch items fail independently.
``/v1/parse``, ``/v1/route``, ``/v1/jobs`` and each batch item fill the bank's ``generic`` schema
into an ``extraction_schema`` that holds only ``instructions``. A request with no
``extraction_schema`` gets none.

An HTTP extraction with a named bank schema needs the complete object from
``openreading schema show NAME`` in ``extraction_schema.json_schema``.

``POST /v1/jobs`` starts an in-memory job and waits for backend submission.
An installed CLI runs during submission. The initial request waits for that session to finish.
``GET /v1/jobs/{job_id}`` advances or reads the job, while
``DELETE /v1/jobs/{job_id}`` drops its local record. A configured API key can read or delete only
jobs it submitted, and a backend scope still applies before polling. The store is process-local
and does not use the run ledger. A count limit caps submissions, and terminal records expire by age.
``OPENREADING_JOB_TTL_S`` expires terminal jobs only. A job that never finishes keeps its slot
until its owner deletes it or the process restarts. Deletion does not call the backend's cancel
method, so remote work and charges may continue after the local record disappears.

Time budgets
------------
HTTP requests have no per-document ``deadline_ms`` override. Direct installed CLI profiles use
``timeout_s`` from the deployment file, defaulting to 300 seconds per document.
The strategy limit defaults to 120 seconds per document. Change it with top-level
``limits.max_duration_per_doc``. Sequential steps share the remaining time.

HTTP status codes
-----------------
200
    A request completed, including partial batches, job submissions, and job reads.
    Job state determines whether processing is still running.
400
    The body or request shape is invalid, a batch or compare count exceeds its limit, or a
    compare body exceeds ``OPENREADING_MAX_COMPARE_BYTES``.
401
    Authentication is enabled and the bearer token is missing or invalid.
403
    The matched API key cannot access the requested backend.
404
    A named backend or job identifier is unknown.
413
    The raw request body exceeds ``OPENREADING_MAX_BODY_BYTES`` on any endpoint, or an
    uploaded file or its metadata exceeds its own limit.
422
    The backend cannot provide a requested feature.
424
    Execution cannot start because required credentials or dependencies are missing.
429
    The in-memory job store has reached its configured limit.
500
    An unexpected internal failure occurred.
502
    A backend returned a terminal provider failure, or the resolved chain produced no response.
504
    A retryable failure exhausted its budget or execution exceeded its deadline.

API keys come from ``OPENREADING_API_KEYS``. Optional backend scopes come from
``OPENREADING_API_KEY_SCOPES`` and can only narrow access. The server resolves backend keys
from its environment and, with ``--keychain``, the OS keychain. Request bodies never carry
credential values. An installed CLI profile requires ``allow_http: true`` in
the deployment configuration before the server registers it. Readers use the
server operator's tools, sign-in and permissions for each accepted document.

The process binds to ``127.0.0.1:8787`` by default. CORS is disabled unless the operator supplies
an origin. Body, batch, compare, and job-store limits are defined and documented in
``openreading.server.app``. Import ``create_app`` to construct the ASGI application.

File uploads
------------
You can send client files to ``/v1/parse``, ``/v1/route``, and ``/v1/jobs`` using
``multipart/form-data``. Existing JSON requests retain their request and response schemas.
For example, curl's ``-F 'file=@report.docx'`` reads the file on the calling machine.
Each backend reads the formats its descriptor claims in ``openreading.adapters``.

Send exactly one binary ``file`` part and one UTF-8 JSON ``request`` text part.
Both parts are required in either order, and the request field must have no filename.
The request requires ``backend`` and accepts the endpoint's existing options.
A null backend keeps default routing for parse and route, while jobs requires a named backend.
Only parse accepts the existing ``keep_candidates`` extension for retaining alternate responses.
An optional ``document`` object permits ``mime_type`` and ``password`` alone.
Source fields and ``document.filename`` are refused even when null, because the upload supplies them.

``openreading.server.uploads`` converts the file into the existing in-memory document representation.
The filename becomes a basename after removing both directory separator styles.
Empty names, dot names, control characters, and names exceeding 255 UTF-8 bytes are refused.
Explicit MIME metadata wins over a specific part header, followed by shared byte and filename inference.
An absent or generic binary header allows inference, and unknown types remain unknown.
Uploads require no ``OPENREADING_SERVER_PATH_ROOT`` because that variable gates server filesystem reads.

File content is limited to 100 MiB, metadata to 1 MiB, and complete request bodies to
``OPENREADING_MAX_BODY_BYTES`` (150 MiB by default). Declared and streamed overflows return 413.
Temporary spools close before dispatch, including malformed input, cancellation, and disconnect paths.
The normalized request retains file bytes for execution, including pending jobs after upload cleanup.
Base64 adds roughly one third to file size, while parsing and adapters can allocate further copies.
The body limit bounds individual requests and does not impose a global concurrency or memory budget.

Authentication precedes decoding, and existing API-key backend scope checks precede dispatch.
Upload storage failures return sanitized 500 envelopes without temporary paths or document passwords.
Multipart parts with duplicate names fail, while duplicate JSON keys keep Python's last-value behavior.
``/docs`` and ``/openapi.json`` describe both encodings from the vendored request schema.
Folder traversal belongs on the client, as demonstrated by ``scripts/upload_folder.py``.
Neither multipart batch intake nor archive extraction is provided by these endpoints.
"""

from __future__ import annotations

from openreading.server.app import ServerConfigError, create_app

# The CLI catches this startup error and renders one tagged line instead of a traceback.
__all__ = ["ServerConfigError", "create_app"]
