# Native Image Edit Extension Implementation Plan

> **For Hermes:** Use `subagent-driven-development` skill to implement this plan task-by-task after the fork/branch is prepared.

**Goal:** Add native image+prompt editing/reference-image support to Hermes image generation, starting with the existing `openai-codex` backend so the user can use ChatGPT/Codex OAuth without a separate `OPENAI_API_KEY` or `FAL_KEY`.

**Architecture:** Keep `image_generate` as text-to-image. Add a separate `image_edit` tool in the existing `image_gen` toolset. The tool delegates to the active image provider when it implements image editing. For the first backend, extend `plugins/image_gen/openai-codex/__init__.py` with an edit path that sends `input_image` content blocks plus the Responses API `image_generation` tool with `action: "edit"` when supported by the Codex endpoint.

**Tech Stack:** Python, Hermes tool registry, Hermes image-gen provider plugins, OpenAI/ChatGPT Codex Responses API, SSE parsing, pytest.

---

## Facts established before planning

### OpenAI documentation findings

Studied:

- `https://developers.openai.com/api/docs/guides/image-generation?image-generation-model=gpt-image-2`
- `https://developers.openai.com/api/docs/guides/images-vision`
- `https://developers.openai.com/api/reference/resources/images/`
- `https://developers.openai.com/api/docs/models/gpt-image-2`

Relevant facts:

1. OpenAI supports image generation and image editing through both the Images API and the Responses API.
2. Responses API is recommended for conversational, iterative, multi-step image workflows.
3. Images can be passed as:
   - fully-qualified image URLs;
   - base64 data URLs;
   - file IDs.
4. Multiple images can be included in the request content array.
5. Responses API image generation tool can be instructed with `action: "generate"`, `action: "edit"`, or `action: "auto"`.
6. If `action: "edit"` is forced without an image in context, OpenAI documents that this should error.
7. `gpt-image-2` accepts text and image input and produces image output. It supports flexible sizes and high-fidelity image inputs.
8. The Images API `/images/edits` accepts one or more source images and a prompt. GPT image models support up to 16 input images there.
9. GPT image models return base64 image data; Hermes already has `save_b64_image()` for that case.

### Hermes documentation findings

Studied:

- `website/docs/developer-guide/image-gen-provider-plugin.md`
- `agent/image_gen_provider.py`
- `tools/image_generation_tool.py`
- `plugins/image_gen/openai-codex/__init__.py`
- `tests/plugins/image_gen/test_openai_codex_provider.py`

Relevant facts:

1. Image backends are plugin providers registered with `ctx.register_image_gen_provider(...)`.
2. The active backend is selected via:

   ```yaml
   image_gen:
     provider: openai-codex
     model: gpt-image-2-medium
   ```

3. Existing provider interface only requires `generate(prompt, aspect_ratio, **kwargs)`.
4. `generate()` has forward-compatible `**kwargs`, but the current `image_generate` tool schema only exposes:
   - `prompt`
   - `aspect_ratio`
5. Current `openai-codex` provider builds this Responses payload shape:

   ```python
   "input": [{
       "type": "message",
       "role": "user",
       "content": [{"type": "input_text", "text": prompt}],
   }],
   "tools": [{
       "type": "image_generation",
       "model": "gpt-image-2",
       "size": size,
       "quality": quality,
       "output_format": "png",
       "background": "opaque",
       "partial_images": 1,
   }]
   ```

6. Current SSE/base64 extraction is already robust and reusable:
   - `_iter_sse_json()`
   - `_extract_image_b64()`
   - `_collect_image_b64()`
7. `save_b64_image()` writes to `$HERMES_HOME/cache/images/` and returns an absolute path consumable by gateway delivery.
8. Gateway and platform delivery already understand `MEDIA:<path>` / absolute image path outputs from image tools.

### Repository/fork findings

Checked locally in `/home/cachorro/.hermes/hermes-agent`:

```text
origin: git@github.com:NousResearch/hermes-agent.git
current branch: main
viewer permission on upstream: READ
GitHub account: Yarlan1503
GitHub token scopes include: repo
existing fork Yarlan1503/hermes-agent: not found
SSH remote git@github.com:Yarlan1503/hermes-agent.git: not reachable
working tree: untracked spikes/ directory exists
```

Conclusion: we cannot push to upstream directly. We can create a fork under `Yarlan1503/hermes-agent`, add it as a remote, and work on a feature branch there. Do not overwrite or delete the existing untracked `spikes/` directory.

---

## Design decision

### Do not extend `image_generate` directly

`image_generate` should remain text-to-image. Adding `input_images`, masks, edit actions, and reference semantics to the same tool would blur two different operations and increase agent misuse.

### Add a sibling tool: `image_edit`

New tool in the same `image_gen` toolset:

```json
{
  "name": "image_edit",
  "description": "Edit or transform existing images using text instructions and one or more reference/input images.",
  "parameters": {
    "type": "object",
    "properties": {
      "prompt": {"type": "string"},
      "input_images": {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 16
      },
      "mask_image": {"type": ["string", "null"]},
      "aspect_ratio": {"type": "string", "enum": ["landscape", "square", "portrait"]},
      "quality": {"type": "string", "enum": ["low", "medium", "high", "auto"]},
      "operation": {"type": "string", "enum": ["edit", "variation", "reference"]}
    },
    "required": ["prompt", "input_images"]
  }
}
```

Initial implementation can accept `mask_image` in the schema but return a controlled `unsupported_argument` error for masks until the Codex path is validated. This prevents painting a false capability.

---

## Phase 0: Prepare fork and branch

### Task 0.1: Create fork under `Yarlan1503`

**Objective:** Make a writable remote without touching upstream.

**Files:** none.

**Command:**

```bash
cd /home/cachorro/.hermes/hermes-agent
gh repo fork NousResearch/hermes-agent --remote=false
```

**Verify:**

```bash
gh repo view Yarlan1503/hermes-agent --json nameWithOwner,isFork,parent,url
```

Expected:

```text
nameWithOwner: Yarlan1503/hermes-agent
isFork: true
parent.nameWithOwner: NousResearch/hermes-agent
```

### Task 0.2: Add fork remote

**Objective:** Keep `origin` as upstream and add a writable `fork` remote.

**Command:**

```bash
cd /home/cachorro/.hermes/hermes-agent
git remote add fork git@github.com:Yarlan1503/hermes-agent.git
git remote -v
```

Expected remotes:

```text
origin git@github.com:NousResearch/hermes-agent.git
fork   git@github.com:Yarlan1503/hermes-agent.git
```

### Task 0.3: Create feature branch

**Objective:** Avoid working on `main`.

**Command:**

```bash
cd /home/cachorro/.hermes/hermes-agent
git fetch origin
git checkout -b feat/native-image-edit origin/main
```

**Verify:**

```bash
git status --short --branch
```

Expected:

```text
## feat/native-image-edit
?? spikes/
```

Do not add `spikes/` unless intentionally promoted into tracked docs/tests.

---

## Phase 1: Spike Codex image input support

### Task 1.1: Complete the existing spike script

**Objective:** Prove whether the ChatGPT/Codex endpoint accepts `input_image` content blocks with the `image_generation` tool.

**Files:**

- Create: `spikes/001-codex-image-input/probe_codex_image_input.py`
- Modify: `spikes/001-codex-image-input/README.md`

**Implementation outline:**

The script should:

1. read Codex OAuth token using `agent.auxiliary_client._read_codex_access_token()`;
2. build Cloudflare headers with `_codex_cloudflare_headers(token)`;
3. load a local image path from CLI argument;
4. convert the image to a data URL with MIME detection;
5. POST to `https://chatgpt.com/backend-api/codex/responses`;
6. use the same SSE parsing logic as the provider;
7. save returned base64 image into `spikes/001-codex-image-input/out/`;
8. write a JSON report with status code, event types observed, and output path.

**Prompt for first spike:**

```text
Using the provided reference image, create a new editorial portrait that preserves the subject identity and comic-paper illustration style, but changes only the background to a neutral archival newspaper texture.
```

**Test input:**

```text
/home/cachorro/Descargas/263bac02-84d8-41fb-87ef-e4db06b13ac7.png
```

**Run:**

```bash
cd /home/cachorro/.hermes/hermes-agent
python spikes/001-codex-image-input/probe_codex_image_input.py \
  --image "/home/cachorro/Descargas/263bac02-84d8-41fb-87ef-e4db06b13ac7.png" \
  --prompt "Using the provided reference image, create a new editorial portrait that preserves the subject identity and comic-paper illustration style, but changes only the background to a neutral archival newspaper texture." \
  --action edit
```

**Expected:** Either:

- success: PNG saved in `spikes/001-codex-image-input/out/`; or
- controlled failure: HTTP status/body captured proving Codex backend does not accept this exact request shape.

### Task 1.2: Spike alternative payload shapes if first one fails

**Objective:** Isolate whether failure is from `action`, `input_image`, data URL size, or tool schema.

Try these variants, one at a time:

1. `tools: [{"type": "image_generation", "model": "gpt-image-2", "action": "auto", ...}]`
2. same input image but omit `model` from tool and let backend default;
3. use `image_url` as data URL;
4. use a temporary HTTP-accessible URL only if a safe local uploader already exists; do not introduce new infra just for the spike;
5. prompt says "generate a new image based on this reference" without forcing edit.

**Update:** `spikes/001-codex-image-input/README.md` with verdict table.

---

## Phase 1 result update — 2026-05-29

The baseline Codex image-input spike is **validated**.

Evidence:

```text
spikes/001-codex-image-input/probe_codex_image_input.py
spikes/001-codex-image-input/out/report_baseline_edit_20260529_183759.json
spikes/001-codex-image-input/out/codex_image_input_baseline_edit_20260529_183759.png
```

Result summary:

```json
{
  "http_status": 200,
  "image_b64_found": true,
  "variant": "baseline",
  "action": "edit"
}
```

Practical conclusion: the ChatGPT/Codex backend accepted `input_image` as a base64 data URL and accepted the `image_generation` tool with `action: "edit"`. The implementation can proceed with local-path-to-data-URL conversion for the first native `image_edit` tool.

---

## Phase 2: Add provider-level edit capability

### Task 2.1: Add helper for local images to data URLs

**Objective:** Convert local paths or existing data URLs into valid `input_image` entries.

**Files:**

- Modify: `plugins/image_gen/openai-codex/__init__.py`
- Test: `tests/plugins/image_gen/test_openai_codex_provider.py`

**Test cases:**

- local PNG path converts to `data:image/png;base64,...`;
- local JPEG path converts to `data:image/jpeg;base64,...`;
- existing `data:image/...` URL is passed through;
- unsupported path returns `invalid_argument`;
- nonexistent path returns `invalid_argument`;
- file above size cap returns `invalid_argument`.

**Proposed helper signature:**

```python
def _image_ref_to_input_image(path_or_url: str, *, max_bytes: int = 25 * 1024 * 1024) -> Dict[str, str]:
    ...
```

Return shape:

```python
{"type": "input_image", "image_url": "data:image/png;base64,..."}
```

### Task 2.2: Generalize payload builder

**Objective:** Let the payload include input images and action without breaking current generate behavior.

**Files:**

- Modify: `plugins/image_gen/openai-codex/__init__.py`
- Test: `tests/plugins/image_gen/test_openai_codex_provider.py`

**Current function:**

```python
def _build_responses_payload(*, prompt: str, size: str, quality: str) -> Dict[str, Any]:
```

**New function:**

```python
def _build_responses_payload(
    *,
    prompt: str,
    size: str,
    quality: str,
    input_images: Optional[List[Dict[str, str]]] = None,
    action: str = "generate",
) -> Dict[str, Any]:
```

**Rules:**

- default `input_images=None`, `action="generate"` must preserve current payload except for explicitly adding `action` only if tests prove safe;
- for edit, content becomes:

```python
[
    {"type": "input_text", "text": prompt},
    {"type": "input_image", "image_url": "data:image/png;base64,..."},
]
```

- tool becomes:

```python
{
    "type": "image_generation",
    "model": API_MODEL,
    "size": size,
    "quality": quality,
    "output_format": "png",
    "background": "opaque",
    "partial_images": 1,
    "action": "edit",
}
```

If Codex rejects `action`, omit `action` and encode edit intent in prompt. The spike decides.

### Task 2.3: Add provider method `edit()`

**Objective:** Keep `generate()` stable while exposing edit capability to the new tool.

**Files:**

- Modify: `plugins/image_gen/openai-codex/__init__.py`
- Test: `tests/plugins/image_gen/test_openai_codex_provider.py`

**Proposed method:**

```python
def edit(
    self,
    prompt: str,
    input_images: List[str],
    aspect_ratio: str = DEFAULT_ASPECT_RATIO,
    operation: str = "edit",
    quality: Optional[str] = None,
    mask_image: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    ...
```

**Rules:**

- require non-empty prompt;
- require 1–16 input images;
- reject `mask_image` initially with `unsupported_argument` unless spike validates mask support;
- use configured tier if `quality` absent;
- save result with prefix `openai_codex_edit_<tier_id>`;
- response includes:

```python
extra={
    "size": size,
    "quality": resolved_quality,
    "operation": operation,
    "input_image_count": len(input_images),
}
```

---

## Phase 3: Add tool-level interface

### Task 3.1: Create `tools/image_edit_tool.py`

**Objective:** Register `image_edit` as a first-class Hermes tool.

**Files:**

- Create: `tools/image_edit_tool.py`
- Modify: `toolsets.py`
- Test: new `tests/tools/test_image_edit_tool.py`

**Schema:** use the JSON schema from the design section.

**Handler behavior:**

1. validate prompt;
2. validate `input_images` list;
3. resolve active provider using `agent.image_gen_registry.get_active_provider()` after plugin discovery;
4. if provider has no callable `edit`, return `provider_unsupported` with a useful message;
5. call `provider.edit(...)`;
6. JSON-serialize provider result.

**Important:** keep tool `check_fn` aligned with image generation availability, but do not hide the tool if active provider lacks edit support; a visible, precise unsupported-provider error is better than silent absence.

### Task 3.2: Add `image_edit` to `image_gen` toolset

**Objective:** Make the tool available wherever image generation is enabled.

**Files:**

- Modify: `toolsets.py`
- Possibly modify: `model_tools.py` if there are hardcoded image tool groups.
- Possibly modify: `acp_adapter/tools.py` if media-result formatting is tool-name-specific.

**Search before editing:**

```bash
grep -R "image_generate" -n toolsets.py model_tools.py acp_adapter tools tests | head -100
```

Use `search_files` instead of shell grep when working through Hermes tools.

**Expected additions:**

```python
"image_gen": {
    "tools": ["image_generate", "image_edit"],
}
```

and any media formatting allowlist that currently only mentions `image_generate`.

### Task 3.3: Tool tests

**Objective:** Prove tool dispatch and error handling without live network.

**Test file:** `tests/tools/test_image_edit_tool.py`

Test cases:

1. missing prompt -> `invalid_argument`;
2. empty `input_images` -> `invalid_argument`;
3. active provider missing -> useful provider error;
4. provider without `edit` -> `provider_unsupported`;
5. provider with `edit` receives exact arguments and result is serialized;
6. `mask_image` passed through only if provider handles it; otherwise provider returns `unsupported_argument`.

---

## Phase 4: Documentation

### Task 4.1: User docs

**Files:**

- Modify: `website/docs/user-guide/features/image-generation.md`

Add a section:

```markdown
## Editing Images / Reference Images
```

Document:

- `image_generate` = text-to-image;
- `image_edit` = image(s)+prompt-to-image;
- supported providers initially: OpenAI Codex only if spike succeeds;
- local path, URL, and data URL behavior;
- masks pending/experimental depending on implementation result;
- outputs are saved to `$HERMES_HOME/cache/images/`.

### Task 4.2: Developer docs

**Files:**

- Modify: `website/docs/developer-guide/image-gen-provider-plugin.md`

Add optional provider capability:

```python
def edit(self, prompt: str, input_images: list[str], ..., **kwargs) -> dict:
    ...
```

Explain that `generate()` remains required; `edit()` is optional and used by `image_edit`.

---

## Phase 5: Verification

### Unit tests

Run focused tests first:

```bash
cd /home/cachorro/.hermes/hermes-agent
python -m pytest \
  tests/plugins/image_gen/test_openai_codex_provider.py \
  tests/tools/test_image_edit_tool.py \
  tests/tools/test_image_generation_plugin_dispatch.py \
  tests/agent/test_image_gen_registry.py \
  -o 'addopts=' -q
```

### Tool discovery smoke

```bash
python - <<'PY'
from model_tools import discover_builtin_tools
names = {t['function']['name'] for t in discover_builtin_tools()}
assert 'image_generate' in names
assert 'image_edit' in names
print('ok')
PY
```

### Live smoke, only after unit tests pass

Use one of the user's existing character references:

```text
/home/cachorro/Descargas/263bac02-84d8-41fb-87ef-e4db06b13ac7.png
```

Prompt:

```text
Create an editorial blog illustration preserving the person’s face, glasses, black shirt, and inked comic-paper style, but place the character in a neutral archival newsroom background. No text.
```

Acceptance:

- tool returns `success: true`;
- output image path exists under `$HERMES_HOME/cache/images/`;
- image can be delivered by final answer using `MEDIA:<path>`;
- if Codex rejects image input, failure is explicit and recorded in spike README.

---

## Phase 6: Branch, push, PR

After implementation:

```bash
git status --short
git add plugins/image_gen/openai-codex/__init__.py tools/image_edit_tool.py toolsets.py tests/ website/docs/
git commit -m "feat: add native image edit tool"
git push -u fork feat/native-image-edit
gh pr create --repo NousResearch/hermes-agent --head Yarlan1503:feat/native-image-edit --base main --fill
```

Do not commit generated images, auth files, `.env`, or cache outputs.

---

## Open questions / risks

1. **Codex endpoint compatibility:** public OpenAI Responses docs support image input + image generation, but Hermes uses `https://chatgpt.com/backend-api/codex/responses`, not `https://api.openai.com/v1/responses`. The spike must prove the Codex backend accepts the same payload shape.
2. **`action` support:** if Codex rejects `action: "edit"`, omit `action` and force edit semantics through the prompt, or fall back to an Images API plugin that requires `OPENAI_API_KEY`.
3. **Data URL size:** data URLs may work for modest PNGs but can bloat payloads. If this fails, investigate Files API or a safe upload path.
4. **Mask support:** public docs support masks in some flows, but the Codex Responses path may require file IDs. Treat masks as phase-2 after basic reference editing works.
5. **Tool schema bloat:** keep `image_edit` narrow. Do not add every OpenAI option initially.
6. **Provider abstraction:** adding optional `edit()` is safer than changing the required `ImageGenProvider` ABC and breaking existing providers.

---

## Recommended next action

First execute Phase 0 and Phase 1 only:

1. create fork and feature branch;
2. complete the existing spike;
3. run the live Codex image-input probe with one reference image;
4. decide implementation branch based on empirical result.

Do not start full tool implementation until the Codex payload compatibility question is resolved.
