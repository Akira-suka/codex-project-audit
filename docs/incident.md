# Six local projects disappeared twice on Windows

An independent observation related to [openai/codex#67678](https://github.com/openai/codex/issues/67678) and [#53954](https://github.com/openai/codex/issues/53954). All counts refer to one Windows installation. No intentional project deletion was reported. The later attempt to reconstruct local metadata was a manual intervention.

## What changed

The comparison below covers the **second disappearance**. The baseline was a verified snapshot after reconstructing project records with their original IDs. The second snapshot came from the same installation after a desktop restart and the loss of those records. This is an observational case, with no controlled cloud response or clean-install reproduction.

| Local evidence | Reconstructed baseline | After restart |
| --- | ---: | ---: |
| Projects in each of the two registries | 12 | 6 |
| Project-to-directory links | 13 | 6 |
| Desktop assignment entries | 69 | 26 |
| IDs explicitly marked projectless | 14 | 57 |
| Affected, non-archived thread rows still present | 39 | 39 |
| Affected rows with a local app-server project ID | 39 | 0 |

All 43 displaced assignment IDs entered the projectless list. Of those, 38 belonged to user threads and one to an agent-created thread. Four had no thread row in **either** snapshot and are excluded from the 39. One working directory changed. The six unaffected projects and 26 unaffected assignments retained their identities.

In a separate history check, every previously observed turn key and item key for these 39 threads was still present. This check compared an earlier pre-repair backup with a later local history index. It did not compare message bodies. The published CLI only checks for the presence of history items.

## Timeline and evidence limits

| Observation | Evidence |
| --- | --- |
| Previous day, package `26.1209.2770.0` | 29 HTTP 404 GET responses on `/gizmos/{project}/conversations` across six distinct cloud projects. The six IDs matched the retired bindings. |
| First disappearance, package `26.1209.5187.0` | Startup reported 12 projects. Six distinct local bindings recorded as retired within roughly four seconds. The next startup reported six projects. |
| Manual intervention | After backing up, the six entries were reintroduced with the original local and server IDs, no cloud backing in the reconstructed project records and empty server project metadata. Existing provisioning files remained in place. |
| Next startup, T+0 | The project migration log again reported 12 projects. |
| T+9.824 s | A thread resume was observed. |
| T+12.457 to T+13.244 s | The 12 provisioning files for six distinct projects had new modification times spanning roughly 787 ms. File contents matched the pre-repair copies byte for byte, including the existing retired state. |
| Subsequent comparison | Six projects remained. A separate offline check using fresh project IDs classified the same 39 conversations as reassigned, with no detachments. |

The 404s came from the **conversation-list** endpoint. They do not establish that a project-detail request failed or a cloud project was deleted. There was no matching new series of list failures in the restart log. File modification times establish a narrow write window, not the exact time of an internal decision. Opening a thread preceded the writes. Causation remains unknown.

A useful question for maintainers is whether stale provisioning records keyed by project identity can be reapplied during reconciliation after the cloud link has been removed. A clean restart with a fresh local ID is a separate test. An offline comparison alone cannot establish persistence through desktop sync.

## Suggested upstream regression cases

Use temporary profiles, synthetic project identities and a stubbed cloud client. Keep a control project, a multi-root project and a desktop-only assignment in each test. Capture membership in both local registries before launch, after initial reconciliation, after resume and after a second restart.

| Controlled input | Proposed invariant |
| --- | --- |
| Conversation list returns 404, project details return 200 | A list failure alone leaves all local project rows, roots, working directories and thread assignments intact. |
| Detail lookup returns 404 once, then succeeds | Retry or expose an unavailable state. Recovery leaves local grouping intact. |
| Confirmed cloud removal without local consent | Detach the cloud binding while preserving the local workspace and its conversations. |
| Existing retired record, same local ID, no cloud backing | Startup and thread resume preserve the independent local project. Repeat reconciliation to check idempotence. |
| Duplicate provisioning records | Each logical binding gets at most one transition. Unrelated projects remain unchanged. |
| Explicitly confirmed local removal | Preserve the intended local removal flow. Assert the affected scope and verify that no sibling project was touched. |

The public [app-server request processor](https://github.com/openai/codex/blob/a7bb0088b71ee078364f8c5a94bfb3596878019d/codex-rs/app-server/src/request_processors/projects.rs#L225-L241) and [storage routine](https://github.com/openai/codex/blob/a7bb0088b71ee078364f8c5a94bfb3596878019d/codex-rs/state/src/runtime/projects.rs#L359-L394) help explain the effect of a local project deletion. They do not establish which desktop action, if any, requested it in this case.

## Reproducing the measurement

The [synthetic fixture](../examples/generate_demo.py) builds an independent 3-to-1 project example. Run the [quick start](../README.md#try-it-with-synthetic-data) to reproduce the classification and matching logic without a real account. The fixture tests the diagnostic method. It does not reproduce an actual desktop client bug.
