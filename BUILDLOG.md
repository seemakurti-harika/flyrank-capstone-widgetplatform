# BUILDLOG - AI Usage

> Honest log of how AI was used in this capstone, what it got wrong, and what I did myself.

## Where AI helped

- **Claude (Anthropic)** produced the first full draft of this repository from the capstone brief: architecture, FastAPI app, SQL migration, token-bucket rate limiter, geo fallback chain, DB-backed job worker, widget JS bundle, tests, proof script, and documentation.
- I ran the server, seed script, and proof script on Windows and used AI assistance to debug errors encountered during execution.
- **What I read:** Project documentation and source code relevant to FastAPI, CORS, rate limiting, and background job processing.
- **What I modified myself:** Updated the LICENSE author name, reviewed the project files, executed commands, and documented the implementation and testing process.

## Where the AI was wrong or sloppy (caught while testing) and what changed

1. **Geo cache broke the fallback proof.** The first draft cached geo results per IP in every mode. After provider A went down, the same IP could still return A's cached answer, so Probe 4 could not be demonstrated. Fix: cache only in `real` mode.
2. **A test asserted the wrong status.** A 100 KB deeply nested JSON case correctly hit the 16 KB size cap (413), not the parser (400). The app was correct, and the test payload was reduced below the size limit.
3. **Proof script cleared the simulated email outage too fast.** The worker did not have enough time to encounter the failure. Fix: hold the outage for 1.5 seconds before clearing it.
4. **Trusting X-Forwarded-For:** The initial approach used the first entry, which could be spoofed. It was changed to use the last entry behind one trusted proxy and made opt-in using `TRUST_PROXY`.
5. **.gitignore hid source code.** The initial configuration ignored `data/`, which also matched the `app/data/` code package. Fix: ignore only the root `/data/` folder.

## Verification done

- Ran `python -m scripts.prove` on my own Windows machine against a local server. All checks passed. The actual output is recorded in `EVIDENCE.md`.
- Additional verification: Record the pytest result here only after running `python -m pytest -v`.
- Demo page testing: Record this only if the demo page was actually opened and tested.
- Not done: Record any tasks that were not completed, such as Docker testing, if applicable.

## What I changed / learned

- **Running a client and a server:** `prove.py` is a client, so it initially failed with `ConnectError` (WinError 10061) because the server was not running. I learned that the FastAPI server must be running before executing the proof script.
- **CORS:** The browser sends an `OPTIONS` preflight request before certain cross-origin POST requests. The API must respond with the appropriate CORS headers to allow the browser to proceed with the actual request. I learned how frontend and backend communication works across different origins.
- **Failure isolation:** A failure in one external service should not interrupt the entire submission process. The geo-provider fallback mechanism tries another provider when one fails, while email processing happens through a background job queue. This helps ensure that lead submissions can still be accepted even when an external provider or email service is temporarily unavailable.
- **Debugging:** I learned how to identify Python errors, check server logs, correct configuration issues, and rerun verification scripts to confirm fixes.
