# conv.sh <i>.. : n_a<i>.webm -> HD card clip (t/libhd) -> light live clip 640x892
for i in "$@"; do b=hg_hd_a$i.webm; [ -s t/libhd/$b ] && [ -s $D/$b ] && continue; rm -f $D/$b; $PY hd_build.py a$i || continue; cp $D/$b t/libhd/$b
"$FF" -v error -y -c:v libvpx-vp9 -i t/libhd/$b -vf "scale=640:892:flags=lanczos" -c:v libvpx-vp9 -pix_fmt yuva420p -crf 38 -b:v 0 -row-mt 1 -threads 6 -deadline good -cpu-used 5 -g 75 -auto-alt-ref 0 -cues_to_front 1 -metadata:s:v:0 alpha_mode=1 t/small.webm && [ $(stat -c%s t/small.webm) -gt 100000 ] && cp t/small.webm $D/$b; ls -la $D/$b; done
