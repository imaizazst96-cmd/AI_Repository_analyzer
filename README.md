# RepoPilot AI — GitHub Repository Analyst Agent

A read-only Streamlit dashboard powered by a single CrewAI agent, `RepositoryAnalystAgent`, using Google's Gemini developer API and three real public GitHub REST tools. Designed for Python 3.12 and Streamlit Community Cloud.

## What you can do

- Enter a public GitHub repository URL and retrieve its real metadata, stars, forks, owner and open-issue count (**includes open pull requests**).
- Inspect language usage (GitHub-reported code bytes and calculated shares).
- Read the decoded README, extracted headings and introductory text. Gemini produces a technical summary when a validated key is available.
- Ask follow-up questions with the selected repository's evidence, the last eight conversation turns (bounded for context), and your preferences.
- Review actual tool and model activity. Initial analysis explicitly executes all three CrewAI tools in Python; during chat, the agent can select the same tools. Successful tool results are reused from the current analysis cache, clearly labelled as such. No fake tool calls or simulated repository data.
- Use New Chat to clear conversation but retain repository evidence; use Clear Analysis to remove current repository, conversation and activity from session state.
- Optionally connect MongoDB Atlas for preferences and the last 20 analyzed repositories. The app works normally without it.

## Files (seven, all in the repository root)

| File | Purpose |
|---|---|
| `app.py` | Streamlit dashboard, sidebar configuration, chat and session state |
| `agent.py` | Single CrewAI analyst, Gemini catalog validation, retries and fallback |
| `tools.py` | Three real CrewAI BaseTool classes, evidence cache and activity logging |
| `github_client.py` | URL validation and unauthenticated GitHub REST calls |
| `memory_store.py` | Optional MongoDB Atlas preferences and history |
| `requirements.txt` | Tested, pinned top-level Python dependencies |
| `README.md` | Setup, deployment, testing and troubleshooting |

## APIs and credentials

| Integration | Required? | How to obtain it |
|---|---|---|
| Gemini API | **Yes, for AI summary/chat** | [Google AI Studio API keys](https://aistudio.google.com/apikey) — sign in and create a key in an eligible project. |
| Public GitHub REST API | **Yes, no key needed** | The app makes read-only requests to `api.github.com`. |
| MongoDB Atlas | **Optional** | [MongoDB Atlas](https://www.mongodb.com/atlas/database) — optional connection URI plus private profile key. |

Gemini key validation queries the official model-list endpoint, then displays the returned Gemini text models that advertise generation support. This does not prove that your account has generation quota, free-tier access or billing eligibility for every listed model. Prefer a Flash model that your account supports; alternatives come only from the validated catalog. Check [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits) and [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing). RepoPilot does not require an OpenAI, Groq or Tavily key.

## Deploy in your browser — no Git or command line required

1. Extract `RepoPilot_AI.zip` on your computer. There should be **exactly seven files**, at the ZIP root.
2. Go to [github.com](https://github.com), sign in and click **+ → New repository** (or New from your repositories page).
3. Name it e.g. `repopilot-ai`; choose Public if you want others to access your code. Do not add any secret credentials. You may leave the repository uninitialized.
4. In the empty repository, click **uploading an existing file**, or choose **Add file → Upload files** on an existing repository.
5. Drag all seven extracted files into the upload area at the repository root. Do not upload the ZIP itself or create folders. Commit the changes.
6. Open [share.streamlit.io](https://share.streamlit.io/) and sign in with GitHub.
7. Select **Create app**, then the option to deploy from an existing GitHub repository. Select your repository, branch (typically `main`), and main file path `app.py`.
8. Under Advanced settings, choose **Python 3.12**. Do not add an API key to GitHub or put it in the source files. No Streamlit secrets are required; keys are entered per session in the sidebar.
9. Click **Deploy**. Wait until the dependencies are installed and the app starts. On any build/runtime error, open Manage app / logs and inspect the error without sharing any credentials.
10. In the app sidebar, paste your **Gemini API key**, click **Validate API key**, select a listed model, then enter a public repository URL and click **Analyze Repository**. Try the follow-up questions below.

If Streamlit's screen labels change, see the [official Community Cloud deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).

## Run locally (optional)

Python 3.12:

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Use only the activation command for your operating system.

## Optional long-term memory

Skip this section to use session memory only. To connect Atlas, create a separate database user with read/write access limited to the `repopilot_ai` database. Configure Atlas network access for the trusted running app and obtain its Python-driver connection URI. Prefer a private deployment or a restricted access arrangement; do not expose an unrestricted database connection. Community Cloud outbound network access may need appropriate Atlas configuration.

Open **Memory → Optional MongoDB Atlas** in the sidebar. Enter the MongoDB URI in its password field and choose a private, randomly generated profile key (at least 20 characters). Reuse the same profile key on future visits to recover your preferences and history. The analyst receives the recent public repository names and URLs and your preferences as optional context, not evidence about past repositories. The app stores a SHA-256 hash of that key as the document namespace; it is **not a full authentication/account system**. Do not share the URI or profile key. After connecting, update preferences and click Save preferences. Each successful analysis saves only the public repository name, URL and analysis time, retaining the last 20. Disconnecting memory stops writes; it does not delete already stored data. For deletion, delete your profile document in Atlas. Failed database operations do not block normal session usage.

## Test checklist

Start with `https://github.com/streamlit/streamlit`.

1. Without Gemini, click Analyze Repository: check statistics, real language chart, decoded README and three app-directed executions (unless an endpoint fails).
2. Validate your Gemini key, generate AI analysis from the README tab, and inspect the model attempt in Agent Activity.
3. In Ask RepoPilot, try: "What is the problem this repository solves, and how would a new Python developer start using it? Explain which claims are directly supported by the README."
4. Follow up: "Which of those technical details can you actually verify from the available sources? What would require reading Python files?" Check that it remembers the conversation and states limitations.
5. Ask: "Call your language analyzer and explain the dominant language and its percentage. Compare it with the second most common language." Inspect the activity panel. The agent may use verified cached evidence instead of calling a tool; when it calls a tool, it is logged.
6. Inspect a different repository, e.g. `https://github.com/pallets/flask`. Check that stats, language chart and README change and the earlier repo's chat is cleared.
7. Try `https://github.com/streamlit/streamlit/tree/develop` and a nonexistent repository. Expect URL validation or GitHub error, not invented results.
8. Test New Chat and Clear Analysis. If MongoDB is enabled, reconnect in a new session with the same private profile key and check history.

## Architecture and reliability

- Repository Info Tool: `GET /repos/{owner}/{repo}`.
- Language Analyzer Tool: `GET /repos/{owner}/{repo}/languages`.
- README Reader Tool: `GET /repos/{owner}/{repo}/readme`, Base64 decoding with GitHub raw-media fallback when needed, extractive preview/heading extraction. The CrewAI analyst produces the AI summary using the tool evidence.
- Metadata, languages and README retrieval are explicitly orchestrated for Analyze Repository, so Gemini cannot prevent the initial retrieval by failing a tool call. The subsequent analysis uses the collected evidence; follow-up tasks offer all three real tools to the same agent, limited to the selected repository.
- The Gemini key is supplied directly to the native CrewAI Gemini provider, not written into source, logs by the app, or globally shared environment variables.
- Transient model errors (429/503, capacity and timeout) trigger bounded exponential backoff with jitter, with at most four top-level attempts and catalog-supported model fallbacks. An unavailable model may trigger immediate fallback. Native tool-call failures can trigger a text-only fallback using actual retrieved data. The SDK uses one HTTP attempt per request, with a 30-second timeout; one CrewAI task can involve multiple model requests. Quota exhaustion cannot always be fixed by fallback.
- Session state is browser-session-specific, bounded chat history and activity log; no database required. Reanalyze to refresh GitHub data.
- Repository content is treated as untrusted evidence, not instructions. The application does not execute code or follow README links. It cannot guarantee LLM resistance to all prompt injection, and it never gives the model Gemini or MongoDB credentials.
- README capture is limited to 24,000 characters; the model receives up to 12,000. Files larger than the 2 MB safety limit are not analyzed. The app discloses missing/partial data.
- GitHub public REST rate limits apply per outbound IP (typically 60 requests/hour without authentication), which may be shared on a hosted app. Repeated analyses can exhaust them. No token is requested. GitHub 403/429, unavailable or moved repositories are handled explicitly.
- Repository stats are snapshots, not real-time streaming. Language percentages are computed from bytes and may round to 99.99% or 100.01%.
- The agent has only the three specified tools. It cannot inspect arbitrary source files, dependency manifests, issue contents, commit history, security vulnerabilities or run the repository; it must not claim it did.

## Troubleshooting

| Symptom | Action |
|---|---|
| Gemini key invalid | Create/check your Google AI Studio key; validate again in the sidebar. |
| 429 quota/rate limit or 503 capacity | Wait and retry. Select another catalog model if eligible; the app retries with backoff and fallback. |
| Model catalog accepts key but generation fails | Catalog access does not guarantee generation access. Check your model's free tier, quota/project and billing eligibility. |
| GitHub 403 or 429 | Wait until the indicated reset time. Other users on the same hosting IP may share unauthenticated limits. |
| GitHub 404 | Check the repository URL; only public repositories are supported. Missing README is reported separately. |
| Summary or chat failed | GitHub facts are still in Overview/README. Review Agent Activity and retry Generate AI analysis or chat. |
| MongoDB unavailable | Check credentials and network access or disconnect memory. It is optional. |
| Deployment install failure | Check Python 3.12 and that requirements.txt is at the repo root; consult Streamlit logs. |

References: [GitHub REST repos](https://docs.github.com/en/rest/repos/repos), [GitHub REST contents](https://docs.github.com/en/rest/repos/contents), [Gemini models](https://ai.google.dev/api/models), [CrewAI LLMs](https://docs.crewai.com/en/concepts/llms).

## Release verification

Verified in Python 3.12: dependency installation and `pip check`, Python syntax/imports, application runtime via Streamlit AppTest, real unauthenticated GitHub metadata/languages/README on public repositories (including `streamlit/streamlit` and `pallets/flask`), language chart and metric card output. Exercised real CrewAI kickoff and native Gemini tool dispatch with simulated SDK responses, model discovery, 429/503 recovery and model fallback, chat and reset controls, and optional memory with a simulated MongoDB client. Live Gemini generation and live Atlas persistence were not tested because no credentials were supplied; Streamlit Community Cloud deployment has not been performed. Validate these integrations in your own deployment using the checklist above.
