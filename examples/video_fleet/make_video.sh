#!/usr/bin/env bash
# frames -> one vertical mp4 of exactly DURATION seconds. a slow push-in on each frame, then 0.4 s cross-dissolves.
#
# inputs:  FRAMES_DIR/*.jpg   vertical frames, sorted by name (default work/video/vertical)
# output:  OUT                 (default work/video/video-60s.mp4), 1080x1920, 30 fps
# needs:   ffmpeg and ffprobe on PATH, python3 for the offset arithmetic
#
# usage: examples/video_fleet/make_video.sh
#        FRAMES_DIR=work/video/vertical OUT=work/video/out.mp4 DURATION=60 examples/video_fleet/make_video.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

FRAMES_DIR=${FRAMES_DIR:-work/video/vertical}
OUT=${OUT:-work/video/video-60s.mp4}
DURATION=${DURATION:-60}
CLIPS=${CLIPS:-work/video/clips}
FPS=30
CLIP_FRAMES=73 # 2.4333 s per clip at 30 fps
FADE=0.4

shopt -s nullglob
frames=("$FRAMES_DIR"/*.jpg)
if [ "${#frames[@]}" -lt 2 ]; then
	echo "make_video: need at least 2 frames in $FRAMES_DIR" >&2
	exit 1
fi
n=${#frames[@]}
mkdir -p "$CLIPS" "$(dirname "$OUT")"
[ "${REDO:-0}" = 1 ] && rm -f "$CLIPS"/*.mp4

# one clip per frame. even frames push in, odd frames pull back, so neighbours never move the same way.
i=0
for f in "${frames[@]}"; do
	i=$((i + 1))
	clip="$CLIPS/$(printf %02d "$i").mp4"
	[ -s "$clip" ] && continue
	if [ $((i % 2)) -eq 1 ]; then Z="min(zoom+0.0006,1.10)"; else Z="if(eq(on,0),1.10,max(zoom-0.0006,1.0))"; fi
	ffmpeg -loglevel error -y -loop 1 -i "$f" \
		-vf "scale=1296:2304,zoompan=z='$Z':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=$CLIP_FRAMES:s=1080x1920:fps=$FPS,format=yuv420p" \
		-frames:v "$CLIP_FRAMES" -c:v libx264 -crf 17 -preset medium "$clip"
done

# the clips overlap by FADE seconds, so the offsets are spread to land exactly on DURATION.
ins=()
for k in $(seq 1 "$n"); do ins+=(-i "$CLIPS/$(printf %02d "$k").mp4"); done
fc=""
prev="[0:v]"
for k in $(seq 1 $((n - 1))); do
	off=$(python3 -c "print(round($k*($DURATION-$CLIP_FRAMES/$FPS)/($n-1),4))")
	fc="$fc${prev}[$k:v]xfade=transition=fade:duration=$FADE:offset=$off[x$k];"
	prev="[x$k]"
done
fade_out=$(python3 -c "print(round($DURATION-0.6,4))")
ffmpeg -loglevel error -y "${ins[@]}" -f lavfi -i anullsrc=r=44100:cl=stereo \
	-filter_complex "${fc}${prev}fade=t=in:d=$FADE,fade=t=out:st=$fade_out:d=0.6[v]" \
	-map "[v]" -map "$n:a" -t "$DURATION" -c:v libx264 -crf 18 -preset medium -pix_fmt yuv420p \
	-c:a aac -b:a 64k -movflags +faststart "$OUT"
ffprobe -v error -show_entries format=duration:stream=width,height,r_frame_rate -of default=nw=1 "$OUT"
