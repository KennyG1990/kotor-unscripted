# Upstream attribution and content boundaries

This is an integration and validation project. It does not claim authorship of KotOR, reone or either co-op implementation.

- [cranebeaker/coop-anything](https://github.com/cranebeaker/coop-anything), reviewed commit `a71be2ca706c5d6e4edc02f957e0081fd2742e43`: workflow, research and harness reference. Its MIT notice is preserved in [third_party/coop-anything-LICENSE](third_party/coop-anything-LICENSE).
- [McChaffeeFAF/kotor-coop](https://github.com/McChaffeeFAF/kotor-coop), selected tag `v0.5.2`, commit `36afec05e1395d3ec84be32dbab357e2116f27be`: reone-based engine and network implementation. Obtain the release and its license notices from the upstream project.
- [ChristopherVR/kotor-coop](https://github.com/ChristopherVR/kotor-coop), evaluated tag `v0.1.0-beta.8`, commit `9f3f9959e05b5b447a32d89dd79cade06c10bd58`: separate native-engine co-op candidate. Obtain its release and license notices upstream.

No game assets, installed game files, engine/release binaries, original or generated saves, raw machine-specific evidence, credentials or account data are included. Upstream software retains its own license; the playbook's MIT notice does not relicense the game or either engine. The original code in this project (the companion program, kotor_player2/, and its tools) is licensed under the GNU General Public License, version 3 ([LICENSE](LICENSE)), decided on 2026-11-22. The modified GPL-3.0 `reone` / `McChaffeeFAF/kotor-coop` engine fork previously developed in `KennyG1990/kotor-coop-player2` is now integrated into [engine/](engine/) ([engine/NOTICE.md](engine/NOTICE.md), [engine/COPYING](engine/COPYING)).
