#!/bin/sh
# Cross-build the bundled standalone FFmpeg tool from unmodified LGPL source.
set -eu
: "${MINGW_PREFIX:?Set MINGW_PREFIX to the x86_64-w64-mingw32- toolchain prefix}"
if [ "$#" -ne 2 ]; then
  echo "Usage: $0 /absolute/path/to/ffmpeg-8.1.3 /absolute/path/to/build" >&2
  exit 2
fi
source_dir=$1
build_dir=$2
mkdir -p "$build_dir"
cd "$build_dir"
"$source_dir/configure" --arch=x86_64 --target-os=mingw32 --enable-cross-compile \
  --cross-prefix="$MINGW_PREFIX" --cc="${MINGW_PREFIX}clang" \
  --disable-autodetect --disable-everything --disable-doc --disable-debug --disable-x86asm \
  --disable-ffplay --disable-ffprobe --enable-ffmpeg --enable-network \
  --enable-protocol=file,pipe,udp --enable-demuxer=h264,mjpeg \
  --enable-muxer=image2pipe,mp4 --enable-decoder=h264,mjpeg \
  --enable-encoder=mjpeg,mpeg4 --enable-parser=h264,mjpeg --enable-filter=fps,scale,format
make -j "${JOBS:-8}" ffmpeg.exe
