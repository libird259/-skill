# One Selling Point, Three Approaches — Pre-Storyboard Creative Selection Guide

Use this guide across **ALL tracks** (`hardware`, `software`, `hybrid`) strictly **between** the **Minimal Read-Only Product Check** and the **4-Keyframe Phone-Width Storyboard Gate**. Never pick cameras, focal lengths, or shot counts before deciding *which creative approach* best proves the product's single selling point.

---

## Step 1: Extract Evidence From the Real Product

Inspect the actual geometry, running interface, live demo, or acoustic/sensor behavior and record four facts in `creative_brief.json`:
1. **`who`**: Who uses this product and in what real situation?
2. **`pain`**: What friction or failure did they previously run into?
3. **`proof_moment`**: At which exact visual or audible moment can a first-time viewer see or hear the difference *for themselves*?
4. **`available_assets` & Provenance Disclosure**: Tag every usable input honestly by provenance (`real_capture`, `web_capture`, `native_capture`, `simulated_input`, `synthesized_audio`, or `demo_asset`).

---

## Step 2: Propose Three Substantively Different Approaches (`同一卖点，三种拍法`)

Hold the **same feature**, **same product facts**, and **same available asset pool** constant across all three options. Write each option with **exactly three sentences + key asset dependency**:

1. **Sentence 1 — First Sight / First Sound (`第一眼看到或听到什么`)**: What immediately enters the viewer's eyes or ears in the opening beat?
2. **Sentence 2 — Value Action (`哪个具体动作让观众理解价值`)**: Which concrete action, state change, or causal handoff proves how the product solves the pain?
3. **Sentence 3 — Lasting Impression (`最后留下什么印象`)**: What unambiguous takeaway remains after removing all titles?
4. **Key Asset Dependency (`最依赖的素材`)**: Which asset or capture condition must be true for this option to succeed?

### Substantive Difference Rule (`至少一项核心维度真正不同`)
The three options MUST differ substantially on at least one of these three structural dimensions:
- **`opening_perspective` (开场视角)**: e.g., macro detail/outcome vs. wide context vs. operator control surface.
- **`reveal_order` (揭示顺序)**: e.g., effect/result before tool vs. sound before visual source vs. control input before response.
- **`proof_mechanism` (证明方式)**: e.g., causal action-reaction relay vs. identical before/after reference comparison vs. perceptual transformation.

> **Anti-Fake-Variety Guard**: Changing only the backdrop color, copy wording, lens focal length, or camera easing curve does **NOT** count as a second approach.
>
> **Same-Asset Executability Rule (`同一素材条件下，三案均可执行`)**: All 3 active options MUST be immediately buildable or shootable with the declared current `available_assets` pool (`"executable_with_available_assets": true`). Never pad the 3 options with a strawman concept that depends on unshot hardware or unavailable footage; ideas requiring additional future shoots may only be noted separately in `optional_future_asset_variant`, never counted as one of the 3 active options.

---

## Step 3: Four Reusable Reference Approaches (Plus Open 5th Option)

These four patterns are starting tools across `hardware`, `software`, and `hybrid` films. Any project is welcome to propose a stronger **5th approach** tailored to its product.

| Approach (`approach_tag`) | When It Works (`成立条件`) | Key Director Decisions (`导演要做的决定`) |
|---|---|---|
| **`result_first`** *(先见结果，再揭原因)* | The product's outcome is immediately visible or audible on its own. | What noticeable change does the viewer perceive first, and at what exact beat do you reveal the product causing it? |
| **`action_relay`** *(动作接力)* | Two shots share a clear directional vector, shape cue, eyeline, or genuine physical/software cause-and-effect. | Where does Shot 1 fix the viewer's eyes, and at what matching screen region/direction does Shot 2 catch the response? Preserve genuine device/software latency instead of faking zero-ms instant snaps. |
| **`sound_first`** *(声音先行)* | The product produces a recognizable signature sound, or real audio proves the value firsthand. | What audio cue opens first, how many seconds/frames later does the frame reveal its source, and how do you protect unmasked acoustic headroom (no competing BGM)? |
| **`same_scene_return`** *(首尾回到同一场景)* | Before-and-after improvement is clearest when judged under identical visual/acoustic conditions. | Which exact framing, reference ruler, or gain-matched test signal stays locked so viewers spot the delta themselves? |

### Dedicated Craft Notes for Action Relay (`重点打磨：动作接力`)
Avoid cramped dual-device side-by-side compositions and jarring jump cuts between UI views:
- **Establish Space Only When Needed**: Use a brief wider shot first *only* when the viewer needs spatial context to understand how two ends belong together; during the decisive action itself, shoot the **control end** and the **response end** cleanly at each end's own best scale and lighting.
- **Catch the Outgoing Eyeline & Motion Vector**: If Shot 1 moves a finger, knob, drag handle, or needle rightward/downward toward an edge, compose Shot 2 so the responding element enters/settles near that same visual landing zone or continues that directional vector cleanly.
- **Keep Authentic Causal Timing**: Preserve real debounce or acoustic/mechanical response latency between the control trigger and the response onset (do not collapse genuine hardware/DSP reaction lag to 0 frames).
- **Cut or Move by Causal Clarity**: Hard cut, continuous camera travel, or `locked_closeup` are all valid—judge strictly by whether a first-time viewer traces cause-to-effect effortlessly on **first-watch `1.0×` real speed**.

---

## Step 4: Director Choice, Mode Routing & Deliverable Continuity

Record the selection inside `creative_brief.json` (linked via `creative_brief_path` in `film.json`), declaring `"executable_with_available_assets": true` on every active option:
- **Autonomous Mode (`selection_mode: "three_options_autonomous"`)**: Recommend `selected_option_id`, explain concretely *why it fits this product's proof*, and explain *the genuine creative trade-off each rejected executable option sacrifices* (`rejected_tradeoffs`, never rejecting an option simply because its assets do not exist), then proceed into the 4-Keyframe 390px Storyboard Gate and camera plan.
- **Co-Creation Mode (`selection_mode: "three_options_cocreation"`)**: Present the 3 structured 3-sentence options and the director's recommendation + trade-offs to the user before locking keyframes.
- **User-Directed Mode (`selection_mode: "user_directed"`)**: When the user already gives a specific creative direction, record it in `creative_brief.json` and execute faithfully along that direction.

### Continuity Into Production (`creative_brief.json` -> Storyboard -> Dynamic Proof -> QA)
1. **4-Keyframe 390px Gate**: Build K1–K4 directly from the selected approach (`K1` opening perspective, `K2` understanding, `K3` value action, `K4` lasting impression/brand).
2. **Real-Speed Dynamic Handoff Sample**: Validate the decisive attention handoff (e.g., sound-to-lock, control-to-response relay, or before-to-after seam) with a short `1.0×` dynamic proof before full rendering.
- **3. Traceable QA Audit (`creative_brief_contract` & Semantic Continuity Gates)**: `scripts/plan.py` embeds `creative_brief` into `edit-plan.json` (excluded from render cache keys so rationale edits never trigger spurious re-renders). At QA time, `scripts/verify_master_mp4.py` verifies brief structure, `executable_with_available_assets: true`, and **on-disk existence of every file listed in `evidence.available_assets.*.files`** (`PASS` / `REVIEW`), while summarizing the chosen direction in `qa_report_<label>.md`. *(Verification boundary: `creative_brief_contract` checks brief completeness and asset presence, not visual semantic alignment between rendered pixels and the chosen option—confirming the video actually executes `selected_option_id` remains `1.0×` human/blind-reviewed.)*
- **4. Same-Position Wait-Echo, Cross-Device Numeric Match Cut & Creative Restraint (`v3.6.0`)**:
  - *Cross-Device Numeric Match Cut*: When bridging hardware LCD/OLED displays to companion UI apps, align the shared readout's visual scale and screen neighborhood across the cut **while keeping authentic medium texture changes** (e.g. pixelated OLED matrix -> crisp glass control), then gently pull back to reveal the new device rather than hiding cuts behind flash/glow wipes. Verify handoffs with `state_continuity_checks` (`observed_state` evidence + `visual_content_check` NCC, allowing legitimate high pixel MAD) rather than preset JSON self-certification.
  - *Same-Position Wait-Echo (`software` audio/timing proofs)*: Let the viewer experience the full pause in `Before` at `1.0×` (pulling out ahead of exit so the playhead remains visible throughout), perform a tight splice with `0 px/s` camera lock, then fade out the playhead smoothly at `After` playback end rather than backward-jumping it to park before an uncluttered product-focused lockup (`"剪掉停顿，留下原声。"`).
  - *Creative Restraint & 4-Pass Native Video Review*: If an existing film (`KEEP_AS_IS`, e.g., PitchLock) already delivers clear proof, resist forced reshoots. Always inspect final MP4s across 4 passes (*viewer instinct*, *director light/composition/transitions*, *acoustic causality/continuity*, *frame-level defect fixes*) using `A/B` proofs judged independently on material fidelity rather than animated light variance.
