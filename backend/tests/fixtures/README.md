# Test fixtures

Every fixture in this folder is synthetic. The people, companies, domains,
threads and recorded LLM responses are invented. Real pilot data never left
the private repo.

- `replay/` holds the L1 pipeline replay scenarios. Regenerate them with
  `python -m scripts.synthetic.gen_replay_fixtures`.
- `golden/` holds the golden manifests and prompt samples that the eval runner
  and the harvest parser tests read. Regenerate them with
  `python -m scripts.synthetic.gen_golden_fixtures`.
- `detection_eval/` holds hand-written expectations.

Both generators are deterministic. Run them from `backend/`.
