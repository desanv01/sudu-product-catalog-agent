import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const root = fileURLToPath(new URL('../', import.meta.url));
export const cuts = new Map([
  ['ambiguity', 52],
  ['batch-merge', 78],
  ['error-unchanged', 42],
]);

const escapedCharacters = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function escape(text) {
  return String(text).replace(/[&<>"']/g, character => escapedCharacters[character]);
}

async function readJson(file) {
  return JSON.parse((await readFile(file, 'utf8')).replace(/^\uFEFF/, ''));
}

export function dependency(name) {
  const moduleRoot = process.env.SUDU_DEMO_NODE_MODULES;
  const base = moduleRoot ? path.join(path.resolve(moduleRoot), '..', 'package.json') : import.meta.url;
  return createRequire(base).resolve(name);
}

function terminalContent(run, beat) {
  const lines = run.output.replace(/\r\n/g, '\n').split('\n');
  if (lines.at(-1) === '') lines.pop();
  const ranges = beat.ranges ?? [beat.lines ?? [1, lines.length]];
  if (!ranges.length) throw new Error(`Empty excerpt for ${run.id}`);
  const omitted = '<span class="ellipsis">[…]</span>';
  const output = [];
  let endOfPreviousRange = 0;
  for (const [first, last] of ranges) {
    if (!Number.isInteger(first) || !Number.isInteger(last) || first <= endOfPreviousRange || last < first || last > lines.length) {
      throw new Error(`Invalid excerpt ${first}–${last} in ${run.id} (${lines.length} lines)`);
    }
    if (first > endOfPreviousRange + 1) output.push(omitted);
    for (let index = first; index <= last; index += 1) {
      const text = escape(lines[index - 1]);
      const focus = beat.focus?.includes(index) || lines[index - 1].startsWith('You> ');
      output.push(focus ? `<span class="focus">${text}</span>` : text);
    }
    endOfPreviousRange = last;
  }
  if (endOfPreviousRange < lines.length) output.push(omitted);
  const command = beat.command === false ? [] : [`<span class="prompt">$ ${escape(run.command)}</span>`];
  return {
    text: [...command, ...output].join('\n'),
    label: output.includes(omitted) || beat.command === false ? 'CLI REPLAY  /  EXCERPT' : 'CLI REPLAY',
  };
}

function sceneMarkup({ id, cut, beat, position, total, run, start }) {
  const transcript = terminalContent(run, beat);
  const metadata = beat.exit ? `EXIT ${run.exitCode}` : '';
  return `<html lang="en"><head><meta charset="utf-8"></head><body><template>
<section id="${id}" class="scene" data-composition-id="${id}" data-width="1920" data-height="1080">
  <header class="masthead"><span class="collection">SUDU AI · Catalog agent</span><span class="chapter">${escape(cut.title)}</span></header>
  <h1 class="heading">${escape(beat.heading)}</h1>
  <main class="evidence">
    <div class="terminal">
      <div class="terminal-head"><span class="terminal-label">${transcript.label}</span><span class="run-meta">${metadata}</span></div>
      <pre class="transcript">${transcript.text}</pre>
    </div>
    <aside class="reading">
      <p class="step">${String(position + 1).padStart(2, '0')} / ${String(cut.beats.length).padStart(2, '0')}</p>
      <h2>${escape(beat.proof)}</h2>
      <p>${escape(beat.note)}</p>
    </aside>
  </main>
  <footer class="footer">
    <div class="progress" aria-hidden="true"><span id="${id}-progress"></span></div>
    <p class="caption">${escape(beat.caption)}</p>
  </footer>
</section>
<script>
  (() => {
    const timeline = gsap.timeline({ paused: true });
    timeline.fromTo('#${id}-progress', { scaleX: ${start / total} },
      { scaleX: ${(start + beat.seconds) / total}, duration: ${beat.seconds}, ease: 'none' }, 0);
    window.__timelines['${id}'] = timeline;
  })();
</script>
</template></body></html>\n`;
}

export async function build(slug) {
  const total = cuts.get(slug);
  if (!total) throw new Error(`Unknown demo ${slug}`);
  const source = path.join(root, 'capture', `${slug}.json`);
  const edit = path.join(root, 'source', `${slug}.edit.json`);
  const [capture, cut, css] = await Promise.all([
    readJson(source), readJson(edit), readFile(path.join(root, 'source/scene.css'), 'utf8'),
  ]);
  const runs = new Map();
  for (const run of capture.runs) {
    if (typeof run.id !== 'string' || !run.id || runs.has(run.id) || typeof run.command !== 'string' ||
        !run.command.trim() || typeof run.output !== 'string' || !run.output.trim() || !Number.isInteger(run.exitCode)) {
      throw new Error(`Invalid or duplicate run in ${path.basename(source)}`);
    }
    runs.set(run.id, run);
  }
  const seconds = cut.beats.reduce((sum, beat) => sum + beat.seconds, 0);
  if (seconds !== total) throw new Error(`Expected ${total}s for ${slug}, got ${seconds}s`);

  const project = path.join(root, '.build', slug);
  const assets = path.join(project, 'assets');
  const compositions = path.join(project, 'compositions');
  await Promise.all([mkdir(assets, { recursive: true }), mkdir(compositions, { recursive: true })]);
  const fonts = ['EBGaramond-700.woff2', 'Inter-400.woff2', 'Inter-700.woff2', 'JetBrainsMono-400.woff2'];
  await Promise.all([
    ...fonts.map(font => copyFile(path.join(root, 'assets', font), path.join(assets, font))),
    copyFile(dependency('gsap/dist/gsap.min.js'), path.join(assets, 'gsap.min.js')),
    writeFile(path.join(project, 'hyperframes.json'), JSON.stringify({ authoringSkill: 'general-video' }, null, 2)),
  ]);

  let start = 0;
  const hosts = [];
  for (const [position, beat] of cut.beats.entries()) {
    const run = runs.get(beat.run);
    if (!run || !Number.isFinite(beat.seconds) || beat.seconds <= 0) {
      throw new Error(`Invalid run or duration on beat ${position + 1} of ${slug}`);
    }
    const id = `${slug}-${position + 1}`;
    await writeFile(path.join(compositions, `${id}.html`), sceneMarkup({ id, cut, beat, position, total, run, start }));
    hosts.push(`<div class="clip mount" id="host-${id}" data-composition-id="${id}" data-composition-src="compositions/${id}.html" data-start="${start}" data-duration="${beat.seconds}" data-track-index="0" data-width="1920" data-height="1080"></div>`);
    start += beat.seconds;
  }
  await writeFile(path.join(project, 'index.html'), `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>${escape(cut.title)}</title>
<style>${css}</style><script src="assets/gsap.min.js"></script></head><body>
<div id="${slug}" data-composition-id="${slug}" data-start="0" data-duration="${total}" data-width="1920" data-height="1080">
${hosts.join('\n')}
</div>
<script>window.__timelines['${slug}'] = gsap.timeline({ paused: true });</script>
</body></html>\n`);
  return { project, beats: cut.beats };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const slugs = process.argv.slice(2);
  for (const slug of slugs.length ? slugs : cuts.keys()) console.log((await build(slug)).project);
}
