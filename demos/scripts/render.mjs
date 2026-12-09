import { spawn } from 'node:child_process';
import { mkdir, rename, stat, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { build, cuts, dependency, root } from './build.mjs';

const cli = path.join(path.dirname(dependency('hyperframes/package.json')), 'bin/hyperframes.mjs');
const ffmpeg = process.env.HYPERFRAMES_FFMPEG_PATH ?? 'ffmpeg';
const working = path.join(root, '.build');
const args = process.argv.slice(2);
const combineOnly = args.includes('--combine');
const muxOnly = args.includes('--mux');
const narrate = args.includes('--narrate');
const requestedCuts = args.filter(arg => !['--combine', '--mux', '--narrate'].includes(arg));
if (combineOnly && requestedCuts.length) throw new Error('--combine uses all three existing exports without rendering');
const slugs = combineOnly ? [] : requestedCuts.length ? [...new Set(requestedCuts)] : [...cuts.keys()];
const temporary = path.join(working, 'tmp');
await mkdir(temporary, { recursive: true });
const environment = {
  ...process.env, DO_NOT_TRACK: '1', HYPERFRAMES_TELEMETRY_DISABLED: '1',
  TEMP: temporary, TMP: temporary, TMPDIR: temporary,
};

function run(command, args, cwd, capture = false) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd, env: environment, stdio: ['ignore', capture ? 'pipe' : 'inherit', 'inherit'] });
    let output = '';
    if (capture) child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk; });
    child.on('error', reject);
    child.on('close', code => code === 0 ? resolve(output) : reject(new Error(`${command} exited with status ${code}`)));
  });
}

async function verify(filename, duration, sizeLimit = Infinity) {
  const output = await run('ffprobe', ['-v', 'error', '-show_streams', '-show_format', '-of', 'json', filename], working, true);
  const { streams, format } = JSON.parse(output);
  const video = streams.find(stream => stream.codec_type === 'video');
  const audio = streams.find(stream => stream.codec_type === 'audio');
  const bytes = (await stat(path.join(working, filename))).size;
  if (video?.codec_name !== 'h264' || video.width !== 1920 || video.height !== 1080 ||
      video.r_frame_rate !== '30/1' || audio?.codec_name !== 'aac' ||
      Math.abs(Number(video.duration) - duration) > 0.04 || Math.abs(Number(format.duration) - duration) > 0.08 ||
      !bytes || bytes >= sizeLimit || Number(format.bit_rate) > 3_500_000) {
    throw new Error(`Unexpected media metadata for ${filename}: ${bytes} bytes, duration ${format.duration}, bitrate ${format.bit_rate}`);
  }
  console.log(`${filename} verified · ${duration}s · ${bytes.toLocaleString('en-US')} bytes`);
}

for (const slug of slugs) {
  const raw = `${slug}-video.mp4`;
  const output = `${slug}.mp4`;
  if (!muxOnly) {
    const { project, beats } = await build(slug);
    let start = 0;
    const midpoints = beats.map(beat => {
      const midpoint = start + beat.seconds / 2;
      start += beat.seconds;
      return midpoint;
    });
    await run(process.execPath, [cli, 'check', '--strict', '--at', midpoints.join(',')], project);
    await run(process.execPath, [cli, 'render', '--fps', '30', '--quality', 'delivery', '--crf', '18',
      '--max-bitrate', '3200k', '--buffer-size', '6400k', '--workers', process.env.SUDU_DEMO_WORKERS ?? '2',
      '--output', path.join(working, raw)], project);
  }
  const audio = narrate ? ['-i', `${slug}-narration.wav`] : ['-f', 'lavfi', '-i', 'anullsrc=sample_rate=48000:channel_layout=stereo'];
  await run(ffmpeg, ['-hide_banner', '-loglevel', 'error', '-y', '-i', raw, ...audio,
    '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-af', 'apad', '-ac', '2',
    '-c:a', 'aac', '-b:a', '96k', '-t', String(cuts.get(slug)), '-movflags', '+faststart', output], working);
  await verify(output, cuts.get(slug));
  await rename(path.join(working, output), path.join(root, output));
}

if (!requestedCuts.length) {
  const list = [...cuts].map(([slug, seconds]) => `file '../${slug}.mp4'\nduration ${seconds}`).join('\n');
  await writeFile(path.join(working, 'concat.txt'), list + '\n');
  const output = 'combined.mp4';
  await run(ffmpeg, ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', 'concat.txt',
    '-map', '0:v:0', '-map', '0:a:0', '-c', 'copy', '-movflags', '+faststart', output], working);
  await verify(output, [...cuts.values()].reduce((sum, seconds) => sum + seconds), 95_000_000);
  await rename(path.join(working, output), path.join(root, output));
}
