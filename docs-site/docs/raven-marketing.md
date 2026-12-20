# Run digital marketing with Raven-Marketing

Campaign plans, SEO/AEO/GEO audits, content briefs, competitor analysis,
budgets, and the full 12-Part engagement flow all follow one methodology, and
every one of them needs the brand's own profile first. Raven-Marketing runs
that methodology for you, grounded in the brand's context and with a human in
front of every live write.

Raven-Marketing is a shipped ACP agent that provisions the open-source
[Digital Marketing Pro](https://github.com/indranilbanerjee/digital-marketing-pro)
(DMP) corpus — 164 skills, 24 specialist role briefs and a stdlib-only Python
toolchain — and serves them through Raven's own skill, file and shell tools.
The corpus is downloaded, not vendored: it ships its own license and release
cadence, and the launcher pins and verifies a specific tag at first launch.

## What it covers

- **Brand setup** — a profile every skill reads: voice, audience, business
  model, channels, compliance.
- **Strategy** — campaign plans, budget allocation, go-to-market, positioning,
  funnel and channel mix, in a phased 30/60/90-day shape.
- **SEO / AEO / GEO** — site audits ranked into a plan, and AI-visibility
  checks across Google AI Mode, AI Overviews, ChatGPT, Perplexity and others.
- **Content** — briefs, calendars, repurposing, and fact-checked drafting.
- **Paid media, email and CRM** — channel plans, budgets, connectors (opt-in).
- **Analytics** — dashboards, attribution, and the continuous-improvement loop.

The 12-Part engagement flow is the spine of the corpus: every brand runs the
same parts in the same order, producing the same four core documents, so work
stays comparable across brands.

## How it works

The launcher (`agents/raven-marketing/run.py`) inherits the host Raven's model
and provider, then provisions DMP at first launch:

1. Downloads the pinned `v3.47.0` tag from codeload.
2. Verifies its sha256, extracts it safely (path escapes are refused), and
   validates that `plugin.json` and at least 100 skills are present.
3. Mounts the 164-skill corpus through `skillForge.localDirs`, so `find_skill`
   and `read_skill` discover it like any other local skills.
4. Replaces `exec` with a same-name tool that adds `CLAUDE_PLUGIN_ROOT`,
   `CLAUDE_MARKETING_HOME` and `DIGITAL_MARKETING_PRO_PUBLISH_DIR` to the child
   environment, and points `python`/`python3` at the running interpreter.
5. Casts a tool gate in front of live writes.

An offline machine points `MARKETING_DMP_DIR` at an existing checkout of the
same tag and skips the download.

## Configure

Set any of these in `agents/raven-marketing/.env` (or export them in the
environment, which wins):

| Variable | Default | Meaning |
| --- | --- | --- |
| `MARKETING_DMP_DIR` | *(none)* | Existing DMP checkout; skips the download and pin check |
| `MARKETING_STATE_ROOT` | `<raven home>/workspace/subagent_sessions/raven-marketing` | Everything the product persists |
| `MARKETING_ACP_HOME` | `<raven home>/subagent_sessions/raven-marketing/acp` | The engine's Agent home |
| `MARKETING_HOME` | `<state root>/marketing_home` | `CLAUDE_MARKETING_HOME`: brands, plans, reports |
| `MARKETING_PUBLISH_DIR` | `<state root>/deliverables` | Visible deliverables |

No key is required: the agent inherits the host's provider and credentials.
Switch the model in host Settings, or per dispatch with `RAVEN_PARENT_MODEL`.

## Model and modes

The agent runs on the host's model (on a PlusVibe host, the `custom` provider).
Three modes trade effort and iterations:

| Mode | Reasoning effort | Intended for |
| --- | --- | --- |
| `medium` | host default | An ordinary task — a brief, an audit, a plan |
| `high` | high | A multi-part engagement one pass will not settle |
| `max` | xhigh | A full 12-Part engagement from intake to growth plan |

## Live writes need a typed yes

A live write is a post, email, ad, CRM change, or anything that acts outside the
workspace. DMP gates these with a single-use approval record: the agent prepares
a preview, asks for a typed yes, records the approval, and only then fires.

Raven-Marketing adds a second, mechanical layer on top: a tool gate refuses any
`exec` that runs `connector_executor.py` with a live flag or
`approval-manager.py` with `approve`/`create-standing`, unless a human approved
that exact command through the host's question prompt. The check is a string
match over the command text, the same limit DMP's own Claude Code hook
documents — a command that reaches those scripts without naming them is not
seen, so keep the host's permission tier at `ask` or `smart`.

## Brand state and deliverables

Every skill reads the brand profile from `CLAUDE_MARKETING_HOME/brands/<slug>/`.
That tree lives under the product state root by default, never in the host's
home. Finished work is published to `DIGITAL_MARKETING_PRO_PUBLISH_DIR/<brand>/`
and named by absolute path in the reply; relative paths resolve against the
session working directory, not the agent home.

## Enable and verify

The folder is discovered like every other shipped agent — no registration step.
Restart the gateway after adding it, then confirm it is ready:

```bash
raven subagents list
# or, for a local checkout:
python agents/raven-marketing/install.py
```

The launcher refuses loudly rather than degrade: a missing model provider, a
corrupt or wrong-version checkout, or a download that fails and has no cache are
all named in the log with the remedy.

## Using it

Ask the host to delegate a marketing task, or open a direct chat with the
instance:

- “Set up a brand for Northwind Roasters — specialty coffee, DTC, Instagram,
  warm/expert voice.”
- “Run a full SEO audit for the active brand and rank the findings into a
  PLAN.md.”
- “Build the Q3 campaign plan: objectives, channel mix, budget, timeline, KPIs.”

Hand the agent the request in the user's own words and the brand it concerns. It
asks only for what the brand profile and its own defaults do not settle, and it
never sends a live write without the typed yes above.

## Testing

`tests/test_agents_marketing_launcher.py` pins the launcher: content
provisioning (download, pin, path-escape refusal), the skill mount, the
rendered plugin slice, the identity file and the mode catalogue.
`tests/test_agents_marketing_flow_exec.py` pins the exec environment and the
live-write gate. Run them with `uv run pytest tests/test_agents_marketing_*.py`.
