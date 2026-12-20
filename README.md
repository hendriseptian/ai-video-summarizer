# AI Video Summarizer

YouTube transcript extraction and AI-powered video analysis.

## Backend runtime

- Runtime: Cloudflare Python Workers (ASGI)
- API: FastAPI
- AI provider: Google Gemini Developer API
- Default model: `gemini-3.8-flash`
- Transcript source: FreeTranscriptAPI

## Gemini configuration

Set the Gemini API key as a Cloudflare Worker secret. Never place the key in frontend files or commit it to this repository.

```bash
npx wrangler secret put GEMINI_API_KEY
```

The secret must be configured in the target Cloudflare Worker environment before Gemini-backed analysis can run. The application returns a sanitized configuration error when it is missing.

The model defaults to `gemini-3.8-flash`. An optional non-secret `GEMINI_MODEL` environment variable can override the default after validating model access in Google AI Studio.

## Local backend tests

```bash
python -m pip install httpx2
python -m unittest discover -s tests -v
```

The tests mock Gemini HTTP responses and do not require a real API key or consume Gemini quota.

## Deployment safety

Changes on feature branches do not deploy the production Cloudflare Worker. The GitHub Pages workflow is configured for `main` only. Do not merge or deploy until the staged tests, Cloudflare runtime validation, and owner approval are complete.
