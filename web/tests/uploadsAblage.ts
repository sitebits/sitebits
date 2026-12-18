// Upload-Ablage wie auf dem Host: 0700 angelegt, Standard-ACL für neue Einträge. Geteilt von
// tests/import-ablage.test.ts und e2e/import/instanz.ts; liegt hier, weil e2e/ nicht im öffentlichen Abzug ist.
import { chmodSync, mkdirSync } from 'node:fs';
import { execFileSync } from 'node:child_process';

export function uploadsEinrichten(pfad: string): void {
  mkdirSync(pfad, { mode: 0o700 });
  chmodSync(pfad, 0o2750);
  execFileSync('setfacl', ['-d', '-m', 'u::rwx,g::r-x,o::---', pfad], { stdio: 'inherit' });
}
