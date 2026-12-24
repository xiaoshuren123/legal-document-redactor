# Queue, memory governor, and Mac Studio supervision

See [`deploy/mac-studio-128g/README.md`](../../deploy/mac-studio-128g/README.md) for capacity math, launchd, and the capability registration contract.

The platform keeps PR #3 auth, audit, registry, and workflows. The SQLite queue is the only scheduler. Two resident `llama-server` processes serve `llm:zh-core` and `llm:en-translate`. On-demand models load through llama-swap or the in-process governor TTL/LRU path.

Admission control reads:

1. configured per-capability / per-model budgets for the active profile (`dual-q8` or `dual-bf16`);
2. resident model servers + platform RSS budget + per-job reservations;
3. system memory pressure (`vm_stat` / `memory_pressure` / `sysctl` on macOS, `/proc/meminfo` on Linux).

If the reservation does not fit, the job stays queued. Idle on-demand models are evicted LRU + TTL before admission is refused.
