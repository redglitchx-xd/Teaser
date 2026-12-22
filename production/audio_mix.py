"""Create an original, voice-free stereo mix and precisely time the supplied steps.

The cue sheet is machine-written beside the WAV. No generative speech, dialogue,
or commercial music is used.
"""
from __future__ import annotations
import argparse
import csv
import math
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

RATE = 48000
DURATION = 58.0


def smooth_fade(length, fade_in, fade_out):
    env = np.ones(length, dtype=np.float64)
    a = min(length, int(fade_in * RATE))
    b = min(length, int(fade_out * RATE))
    if a:
        env[:a] *= np.sin(np.linspace(0, math.pi/2, a))**2
    if b:
        env[-b:] *= np.cos(np.linspace(0, math.pi/2, b))**2
    return env


def place(mix, mono, time_s, gain=1.0, pan=0.0, fade=0.02):
    start = int(round(time_s * RATE))
    if start >= len(mix):
        return
    mono = np.asarray(mono, dtype=np.float64).reshape(-1)
    end = min(len(mix), start + len(mono))
    mono = mono[:end-start]
    f = min(len(mono)//2, int(fade*RATE))
    env = np.ones(len(mono), dtype=np.float64)
    if f:
        ramp = np.sin(np.linspace(0, math.pi/2, f))**2
        env[:f] *= ramp
        env[-f:] *= ramp[::-1]
    theta = (float(pan)+1.0) * math.pi/4
    mix[start:end,0] += mono * env * gain * math.cos(theta)
    mix[start:end,1] += mono * env * gain * math.sin(theta)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--sound-root", type=Path, required=True, help="Extracted SoundPack.zip assets/minecraft/sounds directory")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--cue-sheet", type=Path, required=True)
    args=p.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.cue_sheet.parent.mkdir(parents=True,exist_ok=True)
    n=int(RATE*DURATION)
    t=np.arange(n,dtype=np.float64)/RATE
    mix=np.zeros((n,2),dtype=np.float64)
    cues=[]

    # Original, low-level air and tonal bed (generated from oscillators and
    # filtered noise, not a licensed track or a voice). The side-chain opens
    # around each cut, leaving the Minecraft footsteps and picture room to read.
    rng=np.random.default_rng(21012024)
    white=rng.standard_normal(n)
    sos=butter(3, (40, 620), btype="bandpass", fs=RATE, output="sos")
    wind=sosfilt(sos,white)
    wind /= max(float(np.std(wind)),1e-9)
    wind_env=np.full(n,0.14)
    wind_env[:int(3.0*RATE)] *= np.linspace(0.18,0.68,int(3.0*RATE))
    wind_env[int(18*RATE):int(28*RATE)] *= 0.72
    wind_env[int(48*RATE):] *= 0.38
    wind *= wind_env * 0.022 * smooth_fade(n, 2.8, 1.2)
    mix[:,0] += wind
    mix[:,1] += np.roll(wind, int(0.013*RATE))

    # A restrained, self-authored tonal arc: low, warm partials at the opening,
    # tension only at the reveal, then a single short harmonic title breath.
    def drone(start,end,frequencies,amplitude,attack=1.5,release=2.0,detune=0.12):
        i0,i1=int(start*RATE),min(n,int(end*RATE))
        tt=t[i0:i1]-start
        count=i1-i0
        if not count:return
        env=smooth_fade(count,attack,release)
        tone=np.zeros(count)
        for j,freq in enumerate(frequencies):
            tone += np.sin(2*np.pi*freq*tt + j*0.61) / (1+j*0.42)
            tone += 0.22*np.sin(2*np.pi*(freq+detune)*tt + j*0.83) / (1+j*0.42)
        tone /= max(1.0,len(frequencies))
        tone *= amplitude * env
        mix[i0:i1,0] += tone*0.84
        mix[i0:i1,1] += tone*0.84
    drone(0,20,(55.0,82.41),0.014,3.5,3.0)
    drone(19.0,38.0,(49.0,73.42,110.0),0.012,2.0,3.5)
    drone(39.0,51.0,(41.2,61.74,82.41),0.013,2.0,2.2)
    drone(50.5,53.2,(55.0,82.41,110.0,164.81),0.030,0.25,2.0)
    cues.extend([
        {"start_s":"0.00","end_s":"20.00","source":"original synthesis (filtered air + 55/82.41 Hz tones)","purpose":"quiet opening / ordinary world","gain":"low; -37 dBFS nominal","fade":"3.5 s in / 3.0 s out","pan":"stereo centre"},
        {"start_s":"19.00","end_s":"38.00","source":"original synthesis (49/73.42/110 Hz tones)","purpose":"restrained tension under the distant presence","gain":"low; -38 dBFS nominal","fade":"2.0 s in / 3.5 s out","pan":"stereo centre"},
        {"start_s":"39.00","end_s":"51.00","source":"original synthesis (41.2/61.74/82.41 Hz tones)","purpose":"late-shore escalation","gain":"low; -38 dBFS nominal","fade":"2.0 s in / 2.2 s out","pan":"stereo centre"},
        {"start_s":"50.50","end_s":"53.20","source":"original synthesis (55/82.41/110/164.81 Hz)","purpose":"quiet title-card harmonic breath; no impact or jump-scare","gain":"restrained; -30 dBFS nominal","fade":"0.25 s in / 2.0 s out","pan":"stereo centre"},
    ])

    # These are actual grass step recordings from the downloaded vanilla
    # sound pack. Cues coincide with Steve's short 12.5-16.0 s grass walk.
    step_names=("step/grass1.ogg","step/grass3.ogg","step/grass5.ogg","step/grass2.ogg","step/grass4.ogg")
    step_times=(12.75,13.45,14.15,14.85,15.55)
    for k,(rel,when) in enumerate(zip(step_names,step_times)):
        path=args.sound_root/rel
        if not path.exists():
            raise FileNotFoundError(f"Required supplied grass-step source is missing: {path}")
        audio,sr=sf.read(path,dtype="float32",always_2d=True)
        mono=audio.mean(axis=1).astype(np.float64)
        if sr!=RATE:
            # scipy.signal.resample_poly, integer ratio for 44.1/48 kHz.
            from scipy.signal import resample_poly
            from math import gcd
            g=gcd(RATE,sr)
            mono=resample_poly(mono,RATE//g,sr//g)
        place(mix,mono,when,gain=0.48,pan=(-0.10 if k%2==0 else 0.10),fade=0.012)
        cues.append({"start_s":f"{when:.2f}","end_s":f"{when+len(mono)/RATE:.2f}","source":rel,
                     "purpose":"synchronized Steve grass footstep","gain":"0.48 linear; short transient","fade":"12 ms edges","pan":"alternating slight L/R"})

    # Gentle final air fade followed by transparent linear mastering. The
    # source cues are intentionally mixed quietly; raise the complete stereo
    # master to a safe, audible -3.1 dBFS sample-peak ceiling without changing
    # relative cue levels or dynamics.
    global_env=smooth_fade(n,0.05,0.45)
    mix *= global_env[:,None]
    source_peak=float(np.max(np.abs(mix)))
    target_peak=0.70
    master_gain=target_peak/max(source_peak,1e-9)
    mix *= master_gain
    peak=float(np.max(np.abs(mix)))
    master_db=20*math.log10(master_gain)
    for cue in cues:
        cue["gain"] += f"; master +{master_db:.1f} dB (peak target -3.1 dBFS)"
    args.output.parent.mkdir(parents=True,exist_ok=True)
    sf.write(args.output,mix.astype(np.float32),RATE,subtype="PCM_16")
    with args.cue_sheet.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=("start_s","end_s","source","purpose","gain","fade","pan"))
        w.writeheader();w.writerows(sorted(cues,key=lambda r:float(r["start_s"])))
    check,sr=sf.read(args.output,always_2d=True)
    print(f"Audio mix verified: {args.output}; {len(check)/sr:.3f}s, {sr} Hz, {check.shape[1]} channels, true sample peak {np.max(np.abs(check)):.4f}")
    print(f"Cue sheet: {args.cue_sheet}; {len(cues)} cues; no speech sources")

if __name__=="__main__":
    main()
