# AI Video Summarizer

YouTube transcript extraction and AI-powered video analysis.

## Backend runtime

- Runtime: Cloudflare Python Workers (ASGI)
- API: FastAPI
- AI provider: Google Gemini Developer API
- Default model: `gemini-3.8-flash`
- Transcript source: FreeTranscriptAPI

## Advanced Intelligence v1

The backend preserves the existing report contract and adds structured analysis for:

- Root cause analysis and contributing factors
- Argument evaluation
- Fact, opinion, and inference classification
- Material contradiction detection
- Bias and framing signals
- Evidence quality and knowledge gaps
- Verbatim evidence quote and timestamp verification against the original transcript

Long transcripts retain the existing chunked workflow. A compact prior-chunk context is carried forward for continuity, while evidence quotes must come from the current source chunk and are checked against the original transcript.

The frontend is intentionally unchanged in this backend release. Existing report sections are still populated and can include stronger findings; the new structured `advanced_intelligence` object is also returned for a later UI integration.

## Gemini configuration

Set the Gemini API key as a Cloudflare Worker secret. Never place the key in frontend files or commit it to this repository.

```bash
npx wrangler secret put GEMINI_API_KEY
```

The secret must be configured in the target Cloudflare Worker environment before Gemini-backed analysis can run. The application returns a sanitized configuration error when it is missing.

The model defaults to `gemini-3.8-flash`. An optional non-secret `GEMINI_MODEL` environment variable can override the default after validating model access in Google AI Studio.

## Transcript API configuration

The app supports authenticated FreeTranscriptAPI requests. Configure the key as a Cloudflare Worker secret (never as a frontend variable or committed file):

```bash
npx wrangler secret put FREETRANSCRIPT_API_KEY
```

Create the key in the FreeTranscriptAPI dashboard. Its free account signup currently includes 1,000 one-time credits; each transcript lookup consumes one credit. Without this secret, requests use the provider's anonymous tier, which is limited to 20 requests per hour per IP and may be affected by shared Cloudflare egress traffic.

After adding or changing the secret, deploy a new Worker version. A 429 from the transcript provider is distinct from the app's Gemini quota and request-rate limits.

## Local backend tests

```bash
python -m pip install httpx2
python -m unittest discover -s tests -v
```

The tests mock Gemini HTTP responses and do not require a real API key or consume Gemini quota.

## Deployment safety

Changes on feature branches do not deploy the production Cloudflare Worker. The GitHub Pages workflow is configured for `main` only. Do not merge or deploy until the staged tests, Cloudflare runtime validation, and owner approval are complete.
