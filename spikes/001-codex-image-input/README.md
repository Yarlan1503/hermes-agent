# 001: Codex OAuth image input + image_generation

## Question

Can Hermes' OpenAI-Codex OAuth image-generation path accept `input_image` content blocks in the same Responses request that calls the `image_generation` tool?

## Constraint

Use ChatGPT/Codex OAuth only. Do not use `OPENAI_API_KEY`.

## Given / When / Then

- **Given** a local reference image supplied as a base64 data URL in a Codex Responses request,
- **When** the request includes the `image_generation` tool with `action: "edit"`,
- **Then** the Codex backend should stream an `image_generation_call` result and Hermes should be able to save the returned base64 PNG.

## Files

- Script: `probe_codex_image_input.py`
- Output dir: `out/` (local evidence; do not commit generated image/cache output)
- Input image used:
  `/home/cachorro/Descargas/263bac02-84d8-41fb-87ef-e4db06b13ac7.png`

## Command

```bash
venv/bin/python spikes/001-codex-image-input/probe_codex_image_input.py \
  --image "/home/cachorro/Descargas/263bac02-84d8-41fb-87ef-e4db06b13ac7.png" \
  --prompt "Using the provided reference image, create a new editorial portrait that preserves the subject identity, glasses, black shirt, inked comic-paper illustration style, sepia paper texture, and black border, but changes only the background to a neutral archival newspaper texture. No text." \
  --action edit \
  --variant baseline \
  --size 1024x1024 \
  --quality medium
```

## Result

```json
{
  "http_status": 200,
  "image_b64_found": true,
  "report": "spikes/001-codex-image-input/out/report_baseline_edit_20260529_183759.json",
  "output_image": "spikes/001-codex-image-input/out/codex_image_input_baseline_edit_20260529_183759.png"
}
```

Observed SSE event types included:

- `response.image_generation_call.in_progress`
- `response.image_generation_call.generating`
- `response.image_generation_call.partial_image`
- `response.output_item.done`
- `response.completed`

## Visual verification

The output image preserved the important reference identity/style traits:

- young man with black curly hair;
- rectangular glasses;
- black shirt;
- inked comic/editorial linework;
- sepia paper texture;
- black border;
- neutral archival/newsprint-style background.

Minor caveat: the background contains tiny pseudo-newspaper text texture. It is not clearly readable text, but future prompts should say "illegible newspaper texture, no readable words" if the output must avoid readable text artifacts.

## Verdict: VALIDATED

### What worked

- The ChatGPT/Codex backend accepted a local PNG encoded as a `data:image/png;base64,...` URL inside a `{"type": "input_image"}` content block.
- The same request successfully called the `image_generation` tool with `action: "edit"`.
- The backend streamed image-generation events and returned base64 image data.
- The result was saved as a PNG and visually matched the requested reference-image edit.

### What didn't

- No failure for the baseline path. Alternate payload variants were not needed.
- Mask support was not tested in this spike.
- Multiple input images were not tested in this spike.

### Surprises

- `action: "edit"` appears to be accepted by the Codex backend, not only the public OpenAI Responses API.
- A direct data URL worked; no Files API upload was needed for the tested image size.

### Recommendation for the real build

Proceed with the native Hermes implementation:

1. Add a separate `image_edit` tool instead of overloading `image_generate`.
2. Extend the `openai-codex` image-gen provider with an optional `edit()` method.
3. Convert local paths to data URLs for the first implementation.
4. Keep masks and multiple-image workflows as follow-up tests/features after the single-reference path is unit-tested.
5. Add tests that assert the Codex payload contains both `input_text` and `input_image`, and that the tool includes `action: "edit"`.
