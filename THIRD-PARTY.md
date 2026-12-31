# Other people's work used in Lqani

The code in this repository is under the [MIT licence](LICENSE), except the two model files below.
The Windows and Mac downloads also contain these projects, each under its own licence.
Their full licence texts are in the app folder, under `app\python` (on Mac: `Lqani.app/Contents/Resources/python`).

| Project | Used for | Licence |
|---|---|---|
| [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) (`models/`) | Finding faces | MIT |
| [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) (`models/`) | Comparing faces | Apache 2.0 |
| [Python](https://www.python.org) | Running the app | PSF |
| [OpenCV](https://opencv.org) | Images and videos | Apache 2.0 |
| [FFmpeg](https://ffmpeg.org) (inside OpenCV) | Reading videos | LGPL 2.1 |
| [NumPy](https://numpy.org) | Calculations | BSD |
| [Pillow](https://python-pillow.github.io) | Reading photos | MIT-CMU |
| [pillow-heif](https://github.com/bigcat88/pillow_heif) | iPhone photos | BSD |
| [libheif](https://github.com/strukturag/libheif) (inside pillow-heif) | iPhone photos | LGPL 3 |
| [x265](https://bitbucket.org/multicoreware/x265_git) (inside pillow-heif) | Comes with libheif | **GPL 2** |
| [Angular](https://angular.dev) | Interface | MIT |
| [qrcode-generator](https://github.com/kazuhikoarase/qrcode-generator) | QR code of an event | MIT |
| [RxJS](https://rxjs.dev) | Interface | Apache 2.0 |
| [ONNX Runtime Web](https://onnxruntime.ai) (web version only) | Running the two face models | MIT |

**If you redistribute the Windows or Mac downloads:** they contain x265, which is under the GPL.
Its conditions apply to that library's files. Without `pillow-heif`, the app works and
no longer contains it, but it can't open `.heic` photos.

The Linux package contains only this repository's files. The libraries are downloaded from
[PyPI](https://pypi.org) on first start.

The test and screenshot pictures are public-domain paintings: see
[tests/photos/SOURCES.md](tests/photos/SOURCES.md), [frontend/samples/SOURCES.md](frontend/samples/SOURCES.md) and [docs/SOURCES.md](docs/SOURCES.md).
