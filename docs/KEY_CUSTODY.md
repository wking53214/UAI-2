# Signing-key custody and compromise recovery

**Status: DRAFT for the project owner, operating choices filled in on 2026-11-17 and 2026-12-29 (see the DECIDED marks; what is still open is in the table at the end).** Part 1 is what the code does today, each point read from the source or backed by a
named test. Part 2 is a procedure built on Part 1. Every line marked **DECIDE** is an operating choice this repository
cannot make for you; fill it in before relying on this page. Nothing here has been exercised as a drill.

Labels: **CODE** means read from the source and checked, **TESTED** means a named test in this repository holds it,
**INFERRED** means a consequence I drew and no test shows, **OPEN** means not provided.

## Part 1. What the software does

### The key and the identity are the same thing

- An identity is `uai:ed25519:` plus the public key (`docs/interop/UAI-1.md` section 3). **CODE.** There is no separate
  name that can stay the same while the key changes. Replacing a key means a new identity, and every receiver has to be
  told.
- A `Signer` is built from a 32-byte seed. It refuses pickling, copying and serializing, so the key cannot reach a cache,
  queue or log by accident (`cns_interop/identity.py`). **CODE.**
- `Signer.generate()` draws a seed from the operating system's random source. **CODE.**

### Where the key can live

| Mode | What it means | Status |
|---|---|---|
| Seed in the process | the key is in process memory | works; **not allowed** under `UAI_PROFILE=production` with the pure-Python backend (the signer refuses to start) |
| Seed in the process, OpenSSL backend | same, with `UAI_CRYPTO_BACKEND=cryptography`, which production requires | **CODE.** Key material is still in process memory |
| `Signer.external(agent, sign)` | the key lives in an HSM or keystore; you supply a function that signs bytes | the hook exists and **checks every signature against the identity before it leaves**, so a misconfigured keystore is an error, not a stream of messages every receiver refuses (**CODE**). **No hardware implementation was run here** (`SECURITY_PROFILES.md`) |

**OPEN:** no code reads a key from an operating-system keystore, a file permission check, or a secrets manager. Getting the
seed to the process is entirely the operator's job.

### What a receiver does about a compromised or retired key

- **Revoke.** `revocation.revoke(signer, subject, reason=...)` makes a signed statement that an identity or endorsement is
  untrustworthy. It has **no expiry** and there is **no un-revoke** (`UAI-1.md` section 3). Only the subject itself or an
  authority the receiver lists can revoke; nobody else is heard. A revoke only ever reduces trust. **TESTED**
  (`cns_interop/tests/test_revocation.py::test_a_subject_and_a_listed_authority_may_revoke_and_nobody_else_may`).
- **Rotate.** `revocation.rotate(signer, successor, reason=...)` says "my identity is replaced by `successor`". A receiver
  follows it only if it opted in (`follow_rotation`) **and** the old identity is pinned. **TESTED**
  (`::test_rotation_is_ignored_unless_the_receiver_follows_it_and_only_from_a_pinned_predecessor`).
- **An authority revoking a key that already rotated also withdraws the successor it named.** **TESTED**
  (`::test_an_authority_revoking_a_compromised_key_also_withdraws_the_successor_it_named`).
- **Revocation binds from its effective time, survives a restart, and a stored revocation stops a guard before and after it
  authorizes.** **TESTED** (`::test_a_revocation_binds_from_its_effective_time_and_survives_a_restart`,
  `::test_a_stored_revocation_stops_a_guard_before_and_after_it_authorizes`).
- **A stale list refuses.** With `max_staleness_ms` set, a revocation store that has not been refreshed recently makes the
  receiver answer `unavailable` rather than assume nothing was revoked. **TESTED**
  (`::test_a_stale_or_never_refreshed_list_refuses_instead_of_assuming_nothing_was_revoked`). **CODE:** the limit is off
  unless the receiver sets it.
- **An unreadable store is "unavailable", never "empty".** **TESTED** (`::test_an_unreadable_store_is_unavailable_not_empty`).
- **The Node receiver supports revocation too** (`interop/node/revocation.test.mjs`). **TESTED.**
- **Both receiver programs read the same signed list.** `interop/act.py` and `interop/node/act.mjs` take
  `--revocations <file>` (`{"refreshed_at": <ms>, "statements": [...]}`), `--revocation-authority` and
  `--max-revocation-age-ms`; the production profile requires the list, the age, and at least one revocation authority
  that is not also a decider on `--trust` (audit finding 8: without one, nobody but a stolen key itself can revoke it). A list they cannot read in full stops
  the start. **TESTED** in both languages against the same files (`cns_interop/tests/test_receiver_revocation.py`). **OPEN:**
  getting each new statement into every receiver's file, and setting `refreshed_at` only after a real refresh, is the
  operator's job.

### Why rotation alone is not compromise recovery (SIMULATED)

A rotate statement is signed by the old key. Someone holding a stolen key can sign a rotate naming a successor of their
own. The receiver protections that stop this are the ones above: it follows a rotate only if it chose to, only from a
pinned predecessor, and an authority's revoke withdraws the successor. So after a compromise, **the revoke from an
authority the receiver already trusts is what ends the incident**, not the compromised key's own rotate. Plan on that.
A software simulation of this attack now exists (`interop/key_drill.py`, report and hash in
`evidence/drills/2026-11-17-key-drill/`, held by `tests/test_key_drill.py`). It is a simulation on one machine, not an operational
drill. It shows that an authority's revoke ends the incident whether it arrives before or after the attacker's rotate, and adds two facts
the draft did not have:

- **First statement wins.** If the attacker's rotate reaches a receiver first, the owner's own later rotate to the real successor does not
  take effect there, and the attacker's successor stays followed until an authority revokes.
- **A self-revoke does not withdraw it.** Only a revoke from an authority the receiver lists withdraws the successor the key named.

So the owner cannot repair a stolen key by acting as itself; recovery needs the separate authority (2.1) and a new identity (2.4).

### What the software does not do (OPEN)

- It does not **distribute** revocations. "Statements are signed and stored by each receiver; how they reach it is its own
  business" (`UAI-1.md` section 8). There is no published revocation list and no push channel.
- It does not **detect** a compromise. Nothing watches for a key signing something its owner did not.
- It does not **back up or escrow** keys, enforce key age, or schedule rotation.
- It does not check a **key's file permissions** or where a seed was loaded from.
- Signatures are not shown to be constant time (`SECURITY_PROFILES.md`); no timing measurement was made.

## Part 2. Procedure to adopt (fill in every DECIDE)

### 2.1 Roles

| Role | Who | DECIDE |
|---|---|---|
| Key owner (may sign with the decider key) | The project owner, William N. King, and no one else | **DECIDED 2026-11-17 (project owner)**: one accountable person |
| Revocation authority (may revoke on behalf of the identity) | A separate key from the decider key, kept offline on a hardware token in a safe | **DECIDED 2026-11-17 (project owner)**. Opened in an emergency by the owner or the backup person. The safe's location is kept in the owner's private list, not in this public file |
| Backup person (may order a revocation and open the safe) | | **DECIDED 2026-11-17 (project owner)**: one backup person. **DECIDED 2026-12-29 (project owner)**: this public file gives job titles only; the name is kept in the owner's private list |
| Receiver operators (hold the pin list and the revocation store) | | **DECIDED 2026-12-29 (project owner)**: names and addresses are kept in the owner's private list, not here; section 2.4 emails them |

Keep the revocation authority's key apart from every key it can revoke. A single key that signs decisions and also holds
the only power to revoke it leaves no recovery path when it is stolen. **INFERRED** from the rules in Part 1.

### 2.2 Generation and storage

1. Generate the decider key with `Signer.generate()` on a machine you trust, or inside the HSM or keystore if you use
   `Signer.external`. **DECIDED 2026-11-17 (project owner)**: inside the hardware token, through `Signer.external`. **OPEN, to prove before relying on it**: the
   hook exists and checks every signature against the identity (Part 1), but its tests sign with a software key function,
   never a real token. UAI-1 signs with Ed25519 only, so the token must be able to produce Ed25519 signatures; not every hardware
   token can (**INFERRED**, confirm for the model you buy) before you create the key in it.
2. Production profile: set `UAI_PROFILE=production` and `UAI_CRYPTO_BACKEND=cryptography` (required; the process refuses
   the pure backend with a local seed).
3. Where the seed is stored at rest and how it reaches the process: **DECIDED 2026-11-17 (project owner)**: there is no seed to store. The key is created inside the
   token and never leaves it, and the process asks the token to sign. This replaces an earlier answer of 2026-11-17 (a secrets
   manager), which cannot hold a key that never leaves the token. The software enforces none of this.
4. Record the public identity (`uai:ed25519:...`) and its creation date in a register: **DECIDED 2026-11-17 (project owner)**: a file in this repository (public identities are not secret, and the history shows when each changed).

**Token candidates, from maker documentation searched 2026-12-29. None has been tried with this code.** What is signed is small (74 bytes
for a message), so per-message size limits do not bind. The function passed to `Signer.external` that talks to a token is not written.

| Device | Ed25519 | Source |
|---|---|---|
| YubiKey 5, firmware 5.7.4 or later (PIV) | listed | [YubiKey technical manual](https://docs.yubico.com/hardware/yubikey/yk-tech-manual/yk5-apps-piv.html) |
| YubiHSM 2 (the FIPS variant was not checked) | listed, 2019-byte message limit | [algorithms](https://docs.yubico.com/hardware/yubihsm-2/hsm-2-user-guide/hsm2-algorithms.html), [known issues](https://developers.yubico.com/YubiHSM2/Releases/Known_issues.html) |
| Nitrokey HSM 2 | reported absent (vendor forum, 2020) | [support thread](https://support.nitrokey.com/t/nitrokey-hsm2-support-for-ed25519/2484) |

### 2.3 Planned rotation (no compromise)

1. Generate the successor. Publish its identity to every receiver out of band.
2. Have each receiver **pin the successor** before the old key stops signing.
3. Sign `rotate(old_signer, successor, reason="scheduled rotation")` and deliver it. Receivers that set `follow_rotation`
   follow it from the pinned predecessor.
4. Stop signing with the old key. Have each receiver unpin it. Rotation interval **DECIDED 2026-11-17 (project owner)**: every 12 months. **DECIDED 2026-12-29 (project owner)**: the
   backup person collects a confirmation from each receiver operator that the old key is unpinned.

### 2.4 Suspected compromise (the order matters)

1. **Revoke first.** From the **revocation authority**, sign `revoke(authority_signer, compromised_identity,
   reason="suspected compromise", effective_at=<earliest time you believe the key was exposed>)`. Revocation binds from its
   effective time, so set it to the earliest plausible exposure, not to now. Anything the key signed after that time should
   be re-judged by each receiver. Who may order it **DECIDED 2026-11-17 (project owner)**: the owner or the backup person. How fast: see step 2.
2. **Get it to every receiver.** The software gives you no channel. Channel **DECIDED 2026-11-17 (project owner)**: email to the named receiver
   operators (see 2.1). Time limit **DECIDED 2026-11-17 (project owner)**: every receiver has the statement within 4 hours of the order. Until a receiver has the statement it still trusts the key.
3. **Shorten staleness where you can.** Receivers that set `max_staleness_ms` refuse when they have not refreshed in time,
   which is the safe direction. Value **DECIDED 2026-11-17 (project owner)**: 24 hours, `max_staleness_ms = 86_400_000`, on every receiver. A receiver
   that is offline for more than a day refuses requests until it refreshes.
4. **Stop the old key signing.** Remove it from its store or disable it in the HSM.
5. **Bring up a replacement** identity (2.2), have receivers pin it, and tell them. Do not use `rotate` from the
   compromised key as the recovery step (see Part 1, "Why rotation alone is not compromise recovery").
6. **Review.** Each receiver's audit record (`GrantTable` audit chain) shows every decision it permitted under the old key.
   Find those after the effective time and decide whether to reverse them. Reviewer **DECIDED 2026-11-17 (project owner)**: a second person, independent of the one who
   ordered the revocation. Their name is kept in the owner's private list. **DECIDED 2026-12-29 (project owner)**: the reviewer reads each receiver's audit record and advises; the project owner decides what to reverse.

### 2.5 Loss of the key (no theft)

The identity cannot sign again. Treat it like 2.4 steps 1, 4 and 5, with reason "lost". A lost key cannot be revoked by
itself, which is why the revocation authority must be separate.

### 2.6 Loss of the revocation authority's key

**OPEN, and the most dangerous gap.** A receiver lists its authorities itself, so recovery is a receiver-side change: each
receiver adds a new authority. A second authority key, kept in a place separate from the first, is **DECIDED 2026-11-17 (project owner)**, and it is
kept in the backup person's safe. **DECIDED 2026-12-29 (project owner)**: the owner calls each receiver operator, then emails them the written steps. Phone numbers and addresses are kept in the owner's private list.

### 2.7 Drill

Part 2 has not been run by a person. A **software simulation** of the order of events in 2.4 has been run (see Part 1); it measured
no time and involved no operator, key store or receiver. Before relying on this procedure, rehearse 2.4 against a test deployment: revoke a test key, time how
long until every test receiver refuses it, and write down what you find. Date **DECIDED 2026-11-17 (project owner)**: not scheduled. Until a date is set and the drill is run, treat this procedure as unproven.

## What closing this gap still needs

| Item | Who |
|---|---|
| The private list written: backup person, receiver operators with their phone numbers and addresses, where the first safe is, independent reviewer. This page cannot show that it exists | project owner |
| A drill of 2.4, with timings and results recorded here | operator |
| A real hardware token that signs Ed25519 through `Signer.external`, with a test or recorded run | operator |
| A channel to deliver revocations | operator; a published revocation list is a protocol change and is out of scope for this page |
