# Open-Source Release Scope

This file records the boundary of the first public release.

## Included

- application source code under `src/`;
- the GUI entry point `run_gui.py`;
- dependency manifests;
- source-only unit and regression tests with inline synthetic data;
- repository governance, security, licensing, and contribution documents.

## Excluded from the first release

- executables, bundled runtimes, ZIP transfer packages, and build artifacts;
- internal audit reports, prompts, screenshots, and operational handover documents;
- Office/PDF fixtures and generated sample outputs;
- the legacy `test/` dataset, pending full replacement of realistic identities and real-world organization domains;
- tests that depend on excluded binary fixtures:
  - `tests/formats/test_word_conversion_smoke.py`;
  - `tests/regression/test_gui_export_existing_samples.py`.
- the GUI annotation test that depends on the excluded realistic legacy dataset:
  - `tests/gui/test_review_annotation_flow.py`.

## Release gates

Before changing the GitHub repository to public:

1. run source and history secret scans;
2. run the retained test suite in the clean repository;
3. verify direct and transitive dependency licenses;
4. confirm that no user document, mapping file, absolute internal path, or personal contact information is present;
5. review the complete initial commit;
6. obtain an explicit final approval from the copyright holder.
