# Screen history

Although Coco can operate without retaining screenshots, screen history can preserve details that summaries may miss: What exactly did the earlier email thread say? Where were the files you recently reviewed? Which hotels did you bookmark while planning your trip? Retrieving those details can help Coco draft replies, organize projects, and pick up where you left off.

Coco integrates [StreamEmbed](https://github.com/StarTrail-org/StreamEmbed), introduced in [*Real-time Indexing from Pixels for Screenshot Retrieval*](https://arxiv.org/abs/2611.18516), to **make screen history searchable**. A separate worker samples sensing's existing frames every five seconds and stores screenshots and embeddings locally.

Screenshot history is opt-in. Coco's **Settings → Memory** controls indexing independently of live suggestions. A saved choice takes precedence. Direct service launches can set `COCO_SCREEN_HISTORY_ENABLED=1` to enable it or `COCO_SCREEN_HISTORY_DIR` to choose the storage location. Existing indexes retain their location and format.

The StreamEmbed model can use several GB. The local worker exits after 90 seconds without frames or queries (at least two sampling intervals). The next frame or search restarts it. On macOS, sustained usage above the 7.5 GiB physical footprint budget stops the worker until history is toggled or sensing restarts. This is a sampled guard, so short peaks can exceed the budget.
