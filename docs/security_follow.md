# Security Follow-Up: Voice-Controlled Shop Assistant

A running record of the security questions we raised, the decisions we made, and how we plan to solve them.

**Scenario:** The shop owner (e.g., Sharma ji) updates records by voice, such as customer balances (udhaar). The phone or device stays logged in as the owner while customers are nearby.

---

## Q1. What if someone else speaks and the system obeys them?

**Problem**
- A customer interrupts mid-sentence ("no, it's 400") and the system treats it as the owner's input.
- Worse: a thief or outsider says "remove Anil ji's balance" and the system executes it, because the mic cannot tell who is talking.

**Decision**
- Voice alone is never enough to authorize a sensitive action.
- Every command is checked against who is speaking, not just who is logged in.

**Solution**
1. **Speaker verification**
   - Enroll the owner (and any staff) with 3-5 short utterances and store a speaker embedding (e.g., ECAPA-TDNN via SpeechBrain).
   - For each command, compare the audio with the enrolled embedding (cosine similarity) and accept only above a tuned threshold.
2. **VAD + diarization**
   - Split the audio by speaker so an interrupting customer's segment is separated out.
   - Segments from unverified speakers are ignored and never executed.
3. **Tiered permissions** (most important layer)

   | Risk tier | Examples | Requirement |
   |---|---|---|
   | Low | Add a sale, check a price | Verified voice |
   | High | Remove/edit a balance, delete an entry | Verified voice **plus** a second factor (phone confirm tap, PIN, biometric, or spoken challenge phrase) |

   Nothing destructive executes from voice alone.
4. **Anti-spoofing**
   - Replay/deepfake detection (e.g., AASIST-style models) to resist recordings and cloned voices.
   - Random challenge phrase for high-risk actions.
   - Push-to-talk or "armed" mode so the mic is not always listening to everyone in the shop.

---

## Q2. If the phone is already logged in as Sharma ji, what does "who" mean in the audit log?

**Problem**
- An outsider speaks on a phone the owner left open. The log says "Sharma ji", because the session belongs to him. "Who" proves nothing.

**Decision**
- Treat **session identity** and **speaker identity** as two separate things, and log both.
- A logged-in session does not mean trusted.

**Solution**
- Each audit entry records:
  `session=sharma_ji | speaker=unverified (score 0.31) | action=remove Anil ji's balance | status=blocked`
- Unknown or unverified speaker: sensitive commands are blocked, the log marks "unknown voice", and the audio clip is stored as evidence.
- Sensitive actions require fresh proof of presence (fingerprint, face unlock, PIN, or confirm tap), even if the app is open.
- Auto-lock after short inactivity, with biometric unlock to resume.
- Failed voice match on a sensitive command sends an alert (app notification or WhatsApp) to the owner's own phone.

---

## Safety net (applies to everything)

- **Audit log:** session identity, speaker identity, action, time, audio clip.
- **Undo:** every change is reversible.
- **Owner alerts** for sensitive edits and failed verification attempts.

---

## Trade-offs and open questions

- **False accepts vs. false rejects:** a noisy shop will hurt accuracy. Tune the threshold on real shop audio, and prefer asking for confirmation over silently rejecting.
- **Which second factor?** Phone confirm tap vs. PIN vs. biometric vs. spoken challenge. Needs testing for speed and ease in a busy shop.
- **Staff voices:** how many people can be enrolled, and which tier each can access.
- **Voice cloning risk:** decide how strong the anti-spoofing layer needs to be for the MVP.
- **Data privacy:** where voiceprints and audio clips are stored, and how long they are kept.

---

## Demo plan (hackathon)

1. Owner's voice adds a sale: works.
2. Stranger's voice on the same logged-in phone tries to remove a balance: blocked.
3. Audit log shows session identity and speaker identity side by side.
4. Owner receives an alert on their own phone.
5. A high-risk command from the owner triggers the second-factor confirm.

---

## Next steps

- [ ] Choose a speaker-embedding model and test it on noisy audio.
- [ ] Define the full list of actions and their risk tiers.
- [ ] Pick the second-factor method for high-risk actions.
- [ ] Design the audit log data model (session ID, speaker ID, score, action, status, audio reference).
- [ ] Build the demo flow above.
