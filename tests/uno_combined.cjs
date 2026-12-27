// Host-only smoke test of the delayed-scan, pulse-only Uno HEX with all eight channels.
// Set NODE_PATH to dist/sim/node_modules, then run node tests/uno_combined.cjs <hex>.
const avr = require('avr8js');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const hz = 16e6;
const program = new Uint16Array(16384);
const bytes = new Uint8Array(program.buffer);
for (const line of fs.readFileSync(process.argv[2], 'utf8').trim().split(/\r?\n/)) {
  const record = Buffer.from(line.slice(1), 'hex');
  assert.equal(record.reduce((a, b) => a + b, 0) % 256, 0);
  if (record[3] === 0) bytes.set(record.subarray(4, -1), record.readUInt16BE(1));
}
const cpu = new avr.CPU(program, 2048);
new avr.AVRTimer(cpu, avr.timer0Config);
new avr.AVRIOPort(cpu, avr.portBConfig);
const latch = new avr.AVRIOPort(cpu, avr.portCConfig);
const inputs = new avr.AVRIOPort(cpu, avr.portDConfig);
const spi = new avr.AVRSPI(cpu, avr.spiConfig, hz);
const uart = new avr.AVRUSART(cpu, avr.usart0Config, hz);
let output = '', register = 0, transfers = 0;
uart.onByteTransmit = b => { output += String.fromCharCode(b); };
spi.onTransfer = b => {
  register = ((register << 8) | b) & 0xffffff;
  ++transfers;
  return 0;
};

const drives = [0x8000, 4, 2, 0x1000, 0x4000, 0x2000];
const pair = 0x000400 | 0x000800; // Channels 8 and 7, front L01 and L02.
const scanMs = 200; // Time the last byte of UD1 SCAN enters the emulated UART.
const edges = [], scans = [];
latch.addListener((value, old) => {
  if (!(value & 4) || (old & 4)) return;
  assert.ok(cpu.cycles >= scanMs * 16000, 'Bus latched before UD1 SCAN');
  assert.equal(transfers, 3);
  transfers = 0;
  const drive = register & ~pair;
  const lit = (register & pair) === pair;
  assert.equal(register & pair, lit ? pair : 0, 'L01 and L02 must change together');
  assert.ok(drive === 0 || drives.includes(drive), 'Unexpected output bits');
  if (scans.at(-1) !== drive) scans.push(drive);
  if (edges.at(-1)?.lit !== lit) edges.push({lit, drive, ms: cpu.cycles / 16000});
  // All Up for scan one. Move SW1 to Down during the pulse (group 1, BL4).
  for (const pin of [2, 5, 3, 4]) {
    const changed = pin === 4 && cpu.cycles > 16000 * (scanMs + 430) && [0x8000, 4].includes(drive);
    inputs.setPin(pin, changed ? drive === 0x8000 : !!(drive & 0x3004));
  }
});

// Every channel must be locked before SCAN. Pulse during the first drive of scan two.
const commands = [
  ...Array.from({length: 8}, (_, i) => [20 * (i + 1), 'UD1 PULSE ' + (i + 1) + '\n']),
  [scanMs - 4, 'UD1 SCAN\n'], [scanMs + 474, 'UD1 PAIR 8 7\n'],
  [scanMs + 550, 'UD1 PULSE 2\n'], [scanMs + 785, 'UD1 ON 1\n'],
];
let sent = 0;
while (cpu.cycles < 16000 * (scanMs + 1100)) {
  if (commands.length && cpu.cycles >= 16000 * (commands[0][0] + sent * .5)) {
    const command = commands[0][1];
    assert.ok(uart.writeByte(command.charCodeAt(sent++)));
    if (sent === command.length) {
      commands.shift();
      sent = 0;
    }
  }
  avr.avrInstruction(cpu);
  cpu.tick();
}
assert.deepEqual(edges.map(e => e.lit), [false, true, false]);
assert.equal(edges[1].drive, 0x8000, 'Pulse must preserve the active matrix drive');
const duration = edges[2].ms - edges[1].ms;
assert.ok(Math.abs(duration - 250) < 2);
const cycle = drives.flatMap(d => [d, 0]);
assert.deepEqual(scans.slice(0, 25), [0, ...cycle, ...cycle]);
const lines = output.split('\r\n');
const replies = lines.filter(s => s.startsWith('UD1 '));
assert.match(lines[0], /^UD1 STATE [?]{8} 0 [01]{4}$/);
assert.deepEqual(replies.filter(s => /^UD1 (OK|ERR)/.test(s)),
  [...Array(8).fill('UD1 ERR LOCKED'), 'UD1 OK SCAN', 'UD1 OK 8 7 P', 'UD1 ERR RATE', 'UD1 ERR LOCKED']);
const scan = lines.indexOf('UD1 OK SCAN');
assert.ok(!lines.slice(0, scan).some(line => line.startsWith('SW')));
assert.match(lines[scan + 1], /^UD1 STATE 00000000 1 [01]{4}$/);
const ack = replies.indexOf('UD1 OK 8 7 P');
assert.match(replies[ack + 1], /^UD1 STATE 000000PP 1 [01]{4}$/);
assert.ok(replies.slice(ack + 2).some(s => /^UD1 STATE 00000000 1 [01]{4}$/.test(s)));
const switches = lines.filter(s => s.startsWith('SW'));
const frames = Math.floor(switches.length / 12);
assert.ok(frames >= 12);
const row = Array.from({length: 12}, (_, i) => 'SW' + (i + 1) + ': Up');
assert.deepEqual(switches.slice(0, 12), row);
row[0] = 'SW1: Down';
assert.deepEqual(switches.slice((frames - 1) * 12, frames * 12), row);
console.log(`Combined UD1 passed: ${frames} snapshots, SW1 change, ${duration.toFixed(2)} ms L01 + L02 pulse, RATE and LOCKED.`);
