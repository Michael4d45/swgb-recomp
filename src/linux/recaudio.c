/*
 * recaudio.c - sound capture and muxing for --record out.mp4 on the native
 * host (Linux, macOS).
 *
 * win32hle's software mixer (dsound.c) already mixes every DirectSound buffer
 * (scaled by the sound slider's buffer gain) together with every host audio
 * stream (films from movie.c, CD music from cdaudio.c) at 44.1 kHz stereo
 * before applying the host's master mute (hle_dsound_set_master). Installing
 * hle_dsound_mix_hook captures that pre-master mix into out.mp4.wav even on a
 * headless, muted run (SDL_AUDIODRIVER=dummy).
 *
 * One monotonic clock (linux_rec_clock_ms) drives both video frames (main.c)
 * and audio alignment here. When the recording closes, the WAV is padded or
 * cut to the video's exact length (frames * 44100 / fps) and muxed with the
 * video into the same mp4 via ffmpeg.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#include "win32hle.h"
#include "swgb_linux.h"

#define OUT_RATE 44100
#define SLACK_FRAMES (OUT_RATE * 60 / 1000)   /* 60 ms drift tolerance, as Windows recaudio.c */

static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static int g_enabled;
static int g_started;
static int g_finished;
static int g_have_audio;
static double g_t0_ms;
static char g_mp4[PATH_MAX];
static char g_wav_path[PATH_MAX + 8];
static FILE* g_wav;
static int64_t g_written;
static double g_peak;
static double g_sumsq;
static long g_jumps;

double linux_rec_clock_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec * 1000.0 + (double)t.tv_nsec / 1000000.0;
}

static void write_silence(int64_t frames) {
    static const int16_t zero[2 * 256];
    while (frames > 0) {
        int64_t chunk = frames < 256 ? frames : 256;
        fwrite(zero, 4, (size_t)chunk, g_wav);
        g_written += chunk;
        frames -= chunk;
    }
}

static void on_mix(const float* stereo, int frames, int rate) {
    static int16_t pcm[2 * 8192];
    if (!stereo || frames <= 0 || rate != OUT_RATE) return;
    if (frames > 8192) frames = 8192;
    pthread_mutex_lock(&g_lock);
    if (!g_wav || g_finished) { pthread_mutex_unlock(&g_lock); return; }

    double now_ms = linux_rec_clock_ms();
    int64_t want_end = (int64_t)((now_ms - g_t0_ms) * (OUT_RATE / 1000.0));
    int64_t want_start = want_end - frames;
    int skip = 0;

    if (!g_have_audio) {
        if (want_start > g_written) write_silence(want_start - g_written);
        g_have_audio = 1;
    } else {
        int64_t err = want_start - g_written;
        if (err > SLACK_FRAMES) {
            write_silence(err);
            g_jumps++;
        } else if (err < -SLACK_FRAMES) {
            int64_t drop = -err;
            skip = drop < frames ? (int)drop : frames;
            g_jumps++;
        }
    }

    int out_n = frames - skip;
    if (out_n > 0) {
        for (int k = 0; k < 2 * out_n; k++) {
            float v = stereo[2 * skip + k];
            double av = fabs((double)v);
            if (av > g_peak) g_peak = av;
            g_sumsq += (double)v * (double)v;
            float s = v * 32767.0f;
            pcm[k] = (int16_t)(s > 32767.0f ? 32767 : s < -32768.0f ? -32768 : s);
        }
        fwrite(pcm, 4, (size_t)out_n, g_wav);
        g_written += out_n;
    }
    pthread_mutex_unlock(&g_lock);
}

void linux_recaudio_init(void) {
    pthread_mutex_lock(&g_lock);
    g_enabled = 1;
    g_started = 0;
    g_finished = 0;
    g_have_audio = 0;
    g_written = 0;
    g_peak = 0.0;
    g_sumsq = 0.0;
    g_jumps = 0;
    pthread_mutex_unlock(&g_lock);
    hle_dsound_mix_hook = on_mix;
    fprintf(stderr, "[recaudio] DirectSound: recording win32hle software mix (44100 Hz stereo)\n");
}

void linux_recaudio_start(double t0_ms, const char* mp4) {
    if (!g_enabled || !mp4 || !*mp4) return;
    pthread_mutex_lock(&g_lock);
    if (!g_started && !g_finished) {
        g_started = 1;
        g_t0_ms = t0_ms;
        snprintf(g_mp4, sizeof g_mp4, "%s", mp4);
        snprintf(g_wav_path, sizeof g_wav_path, "%s.wav", mp4);
        g_wav = fopen(g_wav_path, "wb");
        if (!g_wav) {
            fprintf(stderr, "[recaudio] cannot write %s: the recording has no sound\n", g_wav_path);
        } else {
            static char wbuf[1 << 18];
            static const uint8_t hdr[44] = { 0 };
            setvbuf(g_wav, wbuf, _IOFBF, sizeof wbuf);
            fwrite(hdr, 1, sizeof hdr, g_wav);
        }
    }
    pthread_mutex_unlock(&g_lock);
}

static void put32(uint8_t* p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static int run_ffmpeg_mux(const char* mp4, const char* wav, const char* out) {
    pid_t p = fork();
    if (p < 0) return -1;
    if (p == 0) {
        int nul = open("/dev/null", O_RDONLY);
        if (nul >= 0) { dup2(nul, 0); if (nul > 2) close(nul); }
        char* argv[] = {
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
            "-i", (char*)mp4, "-i", (char*)wav,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            (char*)out, NULL
        };
        execvp("ffmpeg", argv);
        _exit(127);
    }
    int status = 0;
    while (waitpid(p, &status, 0) < 0) {
        if (errno != EINTR) return -1;
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

void linux_recaudio_finish(long frames, int fps) {
    if (!g_enabled) return;
    hle_dsound_mix_hook = NULL;

    pthread_mutex_lock(&g_lock);
    if (g_finished || !g_wav) {
        g_finished = 1;
        pthread_mutex_unlock(&g_lock);
        return;
    }
    g_finished = 1;

    int64_t want = (int64_t)frames * OUT_RATE / (fps > 0 ? fps : 30);
    if (want < 0) want = 0;
    if (g_written < want) write_silence(want - g_written);
    fflush(g_wav);
    if (g_written > want) {
        if (ftruncate(fileno(g_wav), (off_t)(44 + want * 4)) != 0) {}
    }

    uint8_t h[44];
    memcpy(h, "RIFF", 4);
    put32(h + 4, (uint32_t)(36 + want * 4));
    memcpy(h + 8, "WAVEfmt ", 8);
    put32(h + 16, 16);
    put32(h + 20, 1u | (2u << 16));             /* PCM, 2 channels */
    put32(h + 24, OUT_RATE);
    put32(h + 28, OUT_RATE * 4);
    put32(h + 32, 4u | (16u << 16));            /* 4 bytes/frame, 16 bits */
    memcpy(h + 36, "data", 4);
    put32(h + 40, (uint32_t)(want * 4));
    fseek(g_wav, 0, SEEK_SET);
    fwrite(h, 1, sizeof h, g_wav);
    fclose(g_wav);
    g_wav = NULL;

    int64_t measured = g_written < want ? g_written : want;
    double secs = (double)want / OUT_RATE;
    double rms = measured > 0 ? sqrt(g_sumsq / (2.0 * (double)measured)) : 0.0;
    double peak = g_peak;
    long jumps = g_jumps;
    pthread_mutex_unlock(&g_lock);

    long nb = 0, np = 0, ns = 0;
    hle_dsound_stats(&nb, &np, &ns);
    fprintf(stderr, "[recaudio] %.2f s of sound, %ld buffers (%ld plays), %ld streams, %ld cursor jumps; "
                    "peak %.1f dBFS, rms %.1f dBFS\n",
            secs, nb, np, ns, jumps,
            peak > 0.0 ? 20.0 * log10(peak) : -120.0,
            rms > 0.0 ? 20.0 * log10(rms) : -120.0);

    struct stat st;
    if (stat(g_mp4, &st) != 0) {
        fprintf(stderr, "[recaudio] no %s: the sound stays in %s\n", g_mp4, g_wav_path);
        return;
    }

    char mux[PATH_MAX + 16];
    snprintf(mux, sizeof mux, "%s.mux.mp4", g_mp4);
    int rc = run_ffmpeg_mux(g_mp4, g_wav_path, mux);
    if (rc == 0 && rename(mux, g_mp4) == 0) {
        unlink(g_wav_path);
        fprintf(stderr, "[recaudio] muxed into %s\n", g_mp4);
    } else {
        unlink(mux);
        fprintf(stderr, "[recaudio] ffmpeg could not mux the sound in (%d): the video is %s, the sound %s\n",
                rc, g_mp4, g_wav_path);
    }
}
