# Source and license notices

The sampler repository’s [root LICENSE](../LICENSE) covers the original tooling. The application you prepare locally contains software from separate sources. Keep its notices with that copy.

| Component | Source | Notice to keep in the prepared directory |
| --- | --- | --- |
| InkTab | [InkTab authors, 2026, supported revision](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a) | Preserve InkTab's full [MIT license](https://github.com/pifulicaa/inktab/blob/3d55d7247aa55248738a15c35e01be9cd0f0383a/LICENSE) as `LICENSE`. |
| Exact CT sampling for InkTab | Exact Chunk Planner contributors, 2026. The source project is `vesuvius-inktab-sampling` at commit `e273867b3877b817786edbe4a9288b780fa686dc`. | Preserve the sampling project's full MIT license as `PLANNER-LICENSE.txt`. |

Use your own authorized copy of InkTab. Keep the original checkout separate from the prepared directory. If the tooling carries a distinct copyright notice, keep its full license alongside the other notices wherever its code is incorporated. This summary cannot replace the license files.

The operator extension uses the existing root sampler components. Both profiles keep the supplied `js/reader-v5.js` with its inline Domenico Russo attribution intact. Neither profile supplies the optional Reader V5 sidecar files. A separately supplied Reader V5 bundle has its own notice at `v5/LICENSE`. Software licenses do not grant access to scans, surface files, labels, model weights or hosted services. Consult the [Vesuvius Challenge data conditions](https://scrollprize.org/data#licenses) for any relevant materials.

Preparing scripts locally and using the live application are separate activities. The full application can contact external services. Generated examples do not establish live compatibility, model accuracy or endorsement by InkTab or the Vesuvius Challenge.
