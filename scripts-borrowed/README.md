# Borrowed Phase 1 scripts — reference copies

These are verbatim copies of executable Python modules, validators, tests, and GitHub Actions workflow definitions used by or supporting the Hometown Redesign Phase 1 Website POC Generator.

## Provenance
- Public source: `hometownredesign/git-content`, branch `chatgpt-worker`, commit `7a517b55e91c296bdaaf05acd7c42f697f7be9ea`.
- Private runtime source: `hometownredesign/git-content-private`, branch `chatgpt-worker`, commit `a42c810c74831a6865835fd328fb23028208e1a7`.
- Destination: `benspilker-yahoo/website-lead-hunting`, branch `duckai-chatgpt`.

The files are for inspection and adaptation planning only. They are not imported by the lead-hunting workflow; no integration or execution is implied. Original source paths are preserved below `phase1-public/` and `phase1-private/`, with workflow YAML grouped under `phase1-public/workflows/`.

The source blob SHA is identical to the copied destination blob SHA for every copied file, confirming byte-for-byte Git blob identity.

## Inventory
- `scripts-borrowed/phase1-public/chatgpt_worker/__init__.py` — source blob `aa5011391a7ffb4d27bd52c032c3e9cfd42bfefb`
- `scripts-borrowed/phase1-public/chatgpt_worker/git_store.py` — source blob `d79a0aacb78cb772c29627c798de66e4ae12b4b8`
- `scripts-borrowed/phase1-public/chatgpt_worker/qa_compat.py` — source blob `5579a2cd6ced0da1fe694ed8d9db653945dc35a5`
- `scripts-borrowed/phase1-public/chatgpt_worker/queue.py` — source blob `8f742f38fbb324c59cee902750a239903ec6b0a3`
- `scripts-borrowed/phase1-public/chatgpt_worker/run_paths.py` — source blob `11245d2e33455ee5637b19016b5666fcb6148da9`
- `scripts-borrowed/phase1-public/chatgpt_worker/scripts/build_evidence_artifact.py` — source blob `56d5b91187f1b8a22be3fb4e387af57fe7bc1f20`
- `scripts-borrowed/phase1-public/chatgpt_worker/scripts/discover_worker_qa.py` — source blob `4d4134a2fd67b3843a524efbe5dadbd74d97a199`
- `scripts-borrowed/phase1-public/chatgpt_worker/scripts/finalize_verified_job.py` — source blob `238067ecf4b11adc9d4038a97a2fc01524cc9460`
- `scripts-borrowed/phase1-public/chatgpt_worker/scripts/handoff_completed_jobs.py` — source blob `a812fb35f67038d9262ef54f2328a812b4b10448`
- `scripts-borrowed/phase1-public/chatgpt_worker/scripts/reconcile_and_dispatch.py` — source blob `d6fdf57108eb0b631ba23393b8ff31405e50af08`
- `scripts-borrowed/phase1-public/chatgpt_worker/scripts/verify_evidence_artifact.py` — source blob `9543c54cb08d7c4d962cb113fd9105ae27266c60`
- `scripts-borrowed/phase1-public/chatgpt_worker/test_image_contract.py` — source blob `762fd38a0c83fd8753b1a1a7176f549df7f6545e`
- `scripts-borrowed/phase1-public/chatgpt_worker/test_qa_compat.py` — source blob `f78494a2ed8cdcd7e33bf05f952a7bd9f0b3fde4`
- `scripts-borrowed/phase1-public/website-poc-generator/validate_candidates.py` — source blob `4fffd7ab9c1b9561bf990e12e58b7456ecf20cc1`
- `scripts-borrowed/phase1-public/website-poc-generator/validate_evidence.py` — source blob `207b9bef65abe4e67eced670dc19d3ea9350fb59`
- `scripts-borrowed/phase1-public/website-poc-generator/tests/test_validate_candidates.py` — source blob `4f885607a0e8f586942cb9850fe807cb5e048183`
- `scripts-borrowed/phase1-public/website-poc-generator/tests/test_validate_evidence.py` — source blob `da694e9284d5cfa2ffa83632f24bab6db407afcf`
- `scripts-borrowed/phase1-private/private_automation/scripts/build_results_index.py` — source blob `e795754cdcc4b14203593324fdeea54bfcdaf350`
- `scripts-borrowed/phase1-private/private_automation/scripts/continuation_policy.py` — source blob `4a38918ee48364bc465f38ad269fa6476dab3564`
- `scripts-borrowed/phase1-private/private_automation/scripts/queue_generation_batch.py` — source blob `f75623035abc636ab3e91c52deb9448fb1ad24ef`
- `scripts-borrowed/phase1-private/private_automation/scripts/run_private_batch.py` — source blob `66f85d6ef169f355b4e93a797967898f1863f530`
- `scripts-borrowed/phase1-private/private_automation/tests/test_continuation_policy.py` — source blob `9c95aaea660b45ccf57b22723af783e318a2c6aa`
- `scripts-borrowed/phase1-public/workflows/handoff-completed-jobs.yml` — source blob `3d37b98e5a83f714d40dcdf03dfb8af1f5987439`
- `scripts-borrowed/phase1-public/workflows/qa-compat-regression.yml` — source blob `374b72dc530aca38e25f4a7d6aa4b56a37843c55`
- `scripts-borrowed/phase1-public/workflows/reconcile-and-dispatch-generation.yml` — source blob `f350741132c8ece66fdc6da674f5c91a794c080b`
