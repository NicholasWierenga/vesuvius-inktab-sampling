# Credits and notices

Copyright (c) 2026 Exact Chunk Planner contributors.

The [project MIT license](../LICENSE) covers this original streaming extension, developed with AI assistance. It covers the 27 runtime files under `entry/` (8), `consumer/` (8) and `producer/` (11, including `continuousD/`), the documentation and the optional helpers [demo.sh](demo.sh), [example.py](example.py), [reference.py](reference.py), [check_result.py](check_result.py) and [verify_release.py](verify_release.py). Retain the copyright and permission notice with copies or substantial portions.

The [renderer patch](../consumer/stridefast.patch) is also MIT-licensed. It modifies a private build copy of this project’s [native renderer](../inspect/native/stridefast/stridefast.cpp). Preserve the [inspector](../inspect/LICENSE) and [native](../inspect/native/LICENSE) notices. The build includes `native/LICENSE` in the executable directory.

[InkTab](https://github.com/pifulicaa/inktab/tree/3d55d7247aa55248738a15c35e01be9cd0f0383a) supplies the separately prepared reader for TIFXYZ decoding and sheet geometry. Follow [reader preparation](../export/README.md#prepare-the-reader) and retain `LICENSE` and `PLANNER-LICENSE.txt` with that private build. The extension does not distribute the prepared reader. [VC-Delta3D](https://github.com/ScrollPrize/vc-delta3d/tree/v0.3.2), other dependencies, toolchains and user-supplied inputs retain their own terms.

Some code comments refer to the generated inputs used during development. Treat the streaming path as experimental. A successful generated example cannot establish field performance, source completeness or permission to process or share another dataset. No upstream endorsement is implied.
