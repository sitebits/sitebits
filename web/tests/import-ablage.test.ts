import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, closeSync, mkdtempSync, openSync, readFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, describe, expect, it } from 'vitest';
import { uploadsEinrichten } from './uploadsAblage';

const ARBEIT: string[] = [];
const SERVER = fileURLToPath(new URL('../../server/src', import.meta.url));
// Tatsächliche Upload-Ablage: strenge Prüfung, restriktive umask und tiefe Ordner.
const PROBE = `
import os, pathlib, sys
sys.path.insert(0, sys.argv[1])
from scanview_server.uploads import anlegen
os.umask(0o077)
anlegen(pathlib.Path(sys.argv[2]), "a" * 32, [("tiefer", "unter", "modell.glb")])
`;

function ablage(): string {
  const wurzel = mkdtempSync(join(tmpdir(), 'scanview-import-ablage-'));
  ARBEIT.push(wurzel);
  const uploads = join(wurzel, 'uploads');
  uploadsEinrichten(uploads);
  return uploads;
}

function pruefeUpload(uploads: string): { status: number | null; stderr: string } {
  const ausgabe = join(uploads, '../probe.log');
  const fd = openSync(ausgabe, 'w', 0o600);
  try {
    const lauf = spawnSync('python3', ['-I', '-c', PROBE, SERVER, uploads], { stdio: ['ignore', fd, fd] });
    if (lauf.error) throw lauf.error;
    return { status: lauf.status, stderr: readFileSync(ausgabe, 'utf8') };
  } finally {
    closeSync(fd);
  }
}

afterEach(() => {
  for (const pfad of ARBEIT.splice(0)) rmSync(pfad, { recursive: true, force: true });
});

describe('Import-Harness: Upload-Rechte wie beim Installer', () => {
  it('echter Upload erbt setgid und Gruppenrechte trotz umask 0077', () => {
    const uploads = ablage();
    const lauf = pruefeUpload(uploads);
    expect(lauf.status, lauf.stderr).toBe(0);
    for (const teil of ['', 'a'.repeat(32), `${'a'.repeat(32)}/tiefer/unter`]) {
      const st = statSync(join(uploads, teil));
      expect(st.mode & 0o7777).toBe(0o2750);
      expect(st.gid).toBe(statSync(uploads).gid);
    }
    expect(statSync(join(uploads, 'a'.repeat(32), 'tiefer/unter/modell.glb')).mode & 0o777).toBe(0o640);
  });

  it.each(['setgid', 'acl'])('Negativkontrolle: ohne %s lehnt der echte Server ab', (fehlt) => {
    const uploads = ablage();
    if (fehlt === 'setgid') chmodSync(uploads, 0o750);
    else execFileSync('setfacl', ['-k', uploads], { stdio: 'inherit' });
    const lauf = pruefeUpload(uploads);
    expect(lauf.status).toBe(1);
    expect(lauf.stderr).toContain('einrichten.sh erneut ausführen');
  });
});
