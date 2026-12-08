"""Synthesize The Ninth Harmonic: a deterministic, original astral fantasy pilot."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile


DURATION = 30
WIDTH, HEIGHT, FPS = 720, 1280, 24
ROOT = Path(__file__).resolve().parent


def traveller_mask(path):
    """Draw one reusable RGBA costume mask, never animation frames."""
    width, height = 240, 400
    pixels = bytearray(width * height * 4)
    for y in range(height):
        for x in range(width):
            hood = ((x - 120) / 49) ** 2 + ((y - 70) / 67) ** 2
            face = ((x - 121) / 31) ** 2 + ((y - 83) / 42) ** 2
            edge = 43 + (y - 104) * 0.205
            robe = y >= 104 and y < 382 and abs(x - 120) < edge
            color = (0, 0, 0, 0)
            if hood < 1 or robe:
                color = (11, 10, 27, 255)
                if robe and abs(x - 120) > edge - 3:
                    color = (77, 145, 164, 255)
                if hood < 1 and hood > 0.88:
                    color = (99, 159, 177, 255)
                if robe and 110 < x < 114:
                    color = (35, 34, 62, 255)
                if face < 1:
                    color = (2, 4, 13, 255)
                if 78 < y < 81 and 105 < x < 137:
                    color = (255, 208, 113, 255)
                if 148 < y < 176 and (abs(x - 120) < 2 or (y < 159 and abs(abs(x - 120) - 9) < 2)):
                    color = (119, 247, 237, 255)
            # An unmistakable asymmetrical tuning staff.
            if 199 <= x <= 202 and 94 <= y <= 387:
                color = (136, 168, 181, 255)
            if (x - 201) ** 2 + (y - 83) ** 2 < 70:
                color = (255, 221, 144, 255)
            index = (y * width + x) * 4
            pixels[index:index + 4] = bytes(color)
    path.write_bytes(
        f"P7\nWIDTH {width}\nHEIGHT {height}\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n".encode()
        + pixels
    )


def caption(text, y, size, start, end, color="e2e5ee", font="Sans"):
    start, end = start * DURATION / 45, end * DURATION / 45
    alpha = f"min(1,max(0,(t-{start})/0.6))*min(1,max(0,({end}-t)/0.6))"
    return (
        f"drawtext=font='{font}':text='{text}':fontsize={size}:fontcolor=0x{color}:"
        f"x=(w-tw)/2:y={y}:alpha='{alpha}':shadowcolor=0x030511:shadowy=2"
    )


def video_graph(duration):
    end = 45
    opening_end, closing_start = 8 * DURATION / 45, 34 * DURATION / 45
    chains = []
    # The expensive spatial expressions run only once, or on a small nebula.
    chains.append(
        "gradients=s=180x320:r=24:c0=0x060b28:c1=0x412569:c2=0x126071:c3=0x130c2c:"
        "n=4:x0=25:y0=80:x1=155:y1=245:type=spiral:speed=0.018:seed=731,"
        "noise=alls=2:allf=t+u:all_seed=731,gblur=sigma=1.2,scale=720:1280:flags=bilinear,format=yuv420p[sky]"
    )
    stars = "lt(mod(X*173+Y*317+X*Y*13,14003),7)*175"
    chains.append(
        f"nullsrc=s=720x1280:r=24,trim=end_frame=1,geq=lum='{stars}':cb=128:cr=128,"
        "loop=loop=-1:size=1:start=0,setpts=N/(24*TB)[stars]"
    )
    chains.append("[sky][stars]blend=all_mode=screen:all_opacity=0.68[space]")
    # Concentric rings, cardinal markers and a diamond form an original seal.
    radius = "sqrt((X-180)*(X-180)+(Y-180)*(Y-180))"
    ring = f"lt(abs({radius}-142),1.3)+lt(abs({radius}-124),0.8)"
    diamond = "lt(abs(abs(X-180)+abs(Y-180)-94),1.6)"
    cross = "lt(abs(X-180),1.3)*between(abs(Y-180),153,173)+lt(abs(Y-180),1.3)*between(abs(X-180),153,173)"
    glyph = f"min(1,{ring}+{diamond}+{cross})"
    chains.append(
        f"nullsrc=s=360x360:r=24,trim=end_frame=1,format=rgba,"
        f"geq=r=255:g=213:b=139:a='255*({glyph})',"
        "loop=loop=-1:size=1:start=0,setpts=N/(24*TB),"
        "rotate='0.06*sin(t*0.3)':c=none:ow=400:oh=400,split[seal][halosrc]"
    )
    chains.append("[halosrc]gblur=sigma=6[halo]")
    chains.append("[space][halo]overlay=x=160:y='275+12*sin(t*0.25)'[lit]")
    chains.append("[lit][seal]overlay=x=160:y='275+12*sin(t*0.25)'[sealed]")
    # A faceted metallic octahedron: each face reflects a different cold hue.
    shape = "lt(abs(X-140)/106+abs(Y-175)/158,1)"
    edge = "lt(abs(abs(X-140)/106+abs(Y-175)/158-0.97),0.025)+lt(abs(X-140),1.2)+lt(abs(Y-175),1.2)"
    chains.append(
        "nullsrc=s=280x350:r=24,trim=end_frame=1,format=rgba,"
        f"geq=r='(45+95*lt(X,140)+50*gt(Y,175)+55*({edge}))':"
        f"g='(65+90*lt(X,140)+45*gt(Y,175)+55*({edge}))':"
        f"b='(95+90*lt(X,140)+35*gt(Y,175)+35*({edge}))':a='255*({shape})',"
        "loop=loop=-1:size=1:start=0,setpts=N/(24*TB),"
        "rotate='0.10*sin(t*0.35)':c=none:ow=360:oh=400[chrome]"
    )
    chains.append(
        f"[sealed][chrome]overlay=x=180:y='540+22*sin(t*0.38)':"
        f"enable='between(t,{opening_end},{closing_start})'[crystal]"
    )
    chains.append(
        "[0:v]format=rgba,loop=loop=-1:size=1:start=0,setpts=N/(24*TB)[traveller]"
    )
    chains.append(
        "[crystal][traveller]overlay=x=240:y='756+3*sin(t*0.7)':"
        f"enable='lt(t,{opening_end})+gte(t,{closing_start})'[scene]"
    )
    decorations = [
        "drawbox=x=56:y=64:w=608:h=1:color=0x9bc4d0@0.5:t=fill",
        "drawbox=x=56:y=1190:w=608:h=1:color=0x9bc4d0@0.5:t=fill",
        caption("A S T R A L   A G E", 90, 20, 0, end, "b9dce1"),
        caption("THE STARS HAVE GONE SILENT", 218, 24, 0.2, 4.2),
        caption("SHE CARRIES THEIR LAST NOTE", 218, 23, 4.2, 8),
        caption("THE NINTH", 207, 54, 8, 13.5, "f2d9aa", "Serif"),
        caption("H A R M O N I C", 269, 36, 8, 13.5, "f2d9aa", "Serif"),
        caption("01   /   THE LISTENING GATE", 1108, 18, 8, 13.5),
        caption("A WORLD HELD IN A SINGLE CHORD", 1014, 21, 14, 20),
        caption("ONE NOTE CAN OPEN IT", 1014, 24, 21, 26),
        caption("ONE NAME MUST BE LEFT BEHIND", 1014, 22, 27, 33.5),
        caption("I REMEMBER", 218, 36, 34.5, 39.5, "f2d9aa", "Serif"),
        caption("HER NAME WAS VEY", 218, 32, 39.5, 44.3, "f2d9aa", "Serif"),
        caption("THE NINTH HARMONIC  /  TO BE CONTINUED", 1117, 17, 39.5, 44.3),
        f"fade=t=out:st={DURATION - 2.3}:d=2.3,format=yuv420p",
    ]
    chains.append("[scene]" + ",".join(decorations) + "[video]")
    return chains


def audio_graph():
    # Detuned sine pairs give a soft analogue beating without any samples.
    progress1 = f"clip((t-{7 * DURATION / 45})/2,0,1)"
    progress2 = f"clip((t-{31 * DURATION / 45})/2,0,1)"
    weights = [f"(1-({progress1}))", f"(({progress1})-({progress2}))", progress2]
    chords = [(110, 164.8138, 246.9417, 261.6256),
              (130.8128, 195.9977, 246.9417, 293.6648),
              (87.3071, 174.6141, 220, 261.6256)]
    pads = []
    for weight, notes in zip(weights, chords):
        voices = [f"(sin(2*PI*{note}*t)+0.65*sin(2*PI*{note * 1.0021:.6f}*t))" for note in notes]
        pads.append(f"({weight})*0.032*({'+'.join(voices)})")
    bass = "0.065*sin(2*PI*55*t)*(0.82+0.18*sin(2*PI*0.13*t))"
    frequency = "if(lt(mod(floor(t*2),4),1),440,if(lt(mod(floor(t*2),4),2),659.255,if(lt(mod(floor(t*2),4),3),783.991,987.767)))"
    arp = f"0.045*sin(2*PI*({frequency})*t)*exp(-8*mod(t,0.5))*min(1,mod(t,0.5)*90)"
    signal = "+".join(pads + [bass, arp])
    return (
        f"aevalsrc=exprs='{signal}':s=44100,lowpass=f=3200,"
        "aecho=0.8:0.8:333|517:0.24|0.15,"
        "pan=stereo|c0=c0|c1=c0,apulsator=hz=0.11:amount=0.18,"
        f"afade=t=in:d=1.2,afade=t=out:st={DURATION - 3}:d=3[audio]"
    )


def main():
    raw_preview = os.environ.get("ASTRAL_PREVIEW_SECONDS")
    duration = min(DURATION, max(0.1, float(raw_preview))) if raw_preview else DURATION
    output = ROOT / "astral-age-sprint.mp4"
    with tempfile.TemporaryDirectory(prefix="astral-") as temporary:
        mask = Path(temporary) / "traveller.pam"
        traveller_mask(mask)
        graph = ";".join(video_graph(duration) + [audio_graph()])
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-threads", "1", "-filter_complex_threads", "1",
            "-i", str(mask), "-filter_complex", graph,
            "-map", "[video]", "-map", "[audio]", "-t", str(duration),
            "-r", str(FPS), "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-threads", "1",
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
            "-map_metadata", "-1", "-metadata", "creation_time=1970-01-01T00:00:00Z",
            "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
            "-movflags", "+faststart", str(output),
        ]
        subprocess.run(command, check=True)
    destination = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    try:
        destination.mkdir(parents=True, exist_ok=True)
        target = destination / output.name
        if target.resolve() != output.resolve():
            shutil.copyfile(output, target)
    except OSError:
        pass
    print(output.resolve())


if __name__ == "__main__":
    main()
