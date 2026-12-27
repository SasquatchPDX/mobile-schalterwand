// UNTER DRUCK v1, Arduino Uno R3. See docs/UNO.md.
// Stock build is a passive USB diagnostic. Enable only commissioned channels.
#include <SPI.h>
#ifndef UD_CHANNELS
#define UD_CHANNELS 0
#endif
#ifndef UD_SCAN
#define UD_SCAN 0
#endif
#ifndef UD_RUN
#define UD_RUN 0
#endif
#ifndef UD_TIMING
#define UD_TIMING 0
#endif
#ifndef UD_WAIT
#define UD_WAIT 0
#endif
#ifndef UD_PAIR
#define UD_PAIR 0
#endif
#ifndef UD_BURST
#define UD_BURST 0
#endif
#ifndef UD_QUAD
#define UD_QUAD 0
#endif
static_assert(!UD_QUAD || UD_BURST, "Four lamps require the short-pulse build");
static_assert(!UD_BURST || UD_PAIR, "Short pulses require the commissioned pair build");
static_assert(!UD_PAIR || (UD_WAIT && UD_CHANNELS == 255), "Pairs require the commissioned waiting build");
static_assert(!UD_WAIT || (UD_SCAN && !UD_TIMING && !UD_RUN), "Wait mode requires pulse-only scanner");
static_assert(!UD_TIMING || (UD_SCAN && !UD_CHANNELS), "Timing mode requires scanner only");
static_assert(UD_CHANNELS >= 0 && UD_CHANNELS <= 255, "Bad channel mask");
static_assert(UD_SCAN == 0 || UD_SCAN == 1, "Bad scanner setting");
static_assert(UD_RUN == 0 || UD_RUN == 1, "Bad operating mode");

constexpr uint8_t latchPin = A2;
constexpr uint8_t sensePins[] = {2, 5, 3, 4};  // BL1, BL2, BL3, BL4

// From schalterwand.h and Sw1..Sw12::getWireStates in schalterwand.cpp.
// Each drive mask packs R2:R1. The four returns share one drive pair.
struct Group {
  uint16_t brown;
  uint16_t yellow;
  uint8_t switchId[4];
};
constexpr Group groups[] = {
  {0x8000, 0x0004, {5, 8, 4, 1}},
  {0x0002, 0x1000, {6, 7, 3, 2}},
  {0x4000, 0x2000, {9, 12, 11, 10}},
};

enum Position : uint8_t { HORIZONTAL = 0, DOWN = 1, UP = 2, INVALID = 3 };
constexpr uint8_t switchCount = 12;
constexpr uint16_t settleMs = 50;
constexpr uint16_t holdMs = 20;
constexpr uint16_t reportMs = 50;
uint8_t stable[switchCount];
uint8_t stepIndex, activeMask, brown;
bool driving, scanComplete;
uint16_t activeDrive;
uint8_t frame[switchCount];
uint8_t nextLine = switchCount;
uint32_t lastScan, lastReport;

// Original SchalterWandRegisters bitfields, packed as R3:R2 (not panel order).
constexpr uint16_t lampBits[8] = {
  0x1000, 0x0100, 0x0002, 0x0001, 0x0200, 0x0400, 0x0008, 0x0004
};
constexpr uint16_t pulseMs = 250, leaseMs = 2500;
uint16_t activePulseMs = pulseMs;
char modes[8];  // 0, 1, P, B. Indexed by legacy channel minus one.
uint32_t started[8], refreshed[8], lastStart, lastStatus;
uint8_t lit;
bool startedOnce, initialized;
uint8_t stepChannel, recentChannels;
char commandLine[24];
uint8_t lengthUsed;
bool discard;
uint32_t lastByte;

void drive(uint16_t matrix) {
  if (!initialized) return;
  uint16_t packed = 0;
  for (uint8_t i = 0; i < 8; ++i) {
    if (lit & bit(i)) packed |= lampBits[i];
  }
  digitalWrite(latchPin, LOW);
  SPI.transfer(highByte(packed));
  SPI.transfer(lowByte(packed) | (highByte(matrix) & 0xF0));
  SPI.transfer(lowByte(matrix) & 0x06);
  digitalWrite(latchPin, HIGH);
}

void startBus() {
  if (initialized || !(UD_CHANNELS || UD_SCAN)) return;
  digitalWrite(latchPin, LOW);
  pinMode(latchPin, OUTPUT);
  SPI.begin();
  SPI.beginTransaction(SPISettings(1000000, MSBFIRST, SPI_MODE0));
  initialized = true;
  drive(0);
}

uint8_t samplePins() {
  uint8_t active = 0;
  for (uint8_t i = 0; i < 4; ++i) {
    if (digitalRead(sensePins[i])) active |= bit(i);
  }
  return active;
}

// Service mode: observe a single drive at a time, never drive a BL input.
void timingTrace() {
  const uint16_t masks[] = {0x8000, 4, 2, 0x1000, 0x4000, 0x2000};
  for (uint8_t n = 0; n < 6; n++) {
    uint8_t v[10];
    v[0] = samplePins();
    drive(masks[n]);
    delayMicroseconds(100);
    v[1] = samplePins();
    delay(1);
    v[2] = samplePins();
    delay(9);
    v[3] = samplePins();
    drive(0);
    delayMicroseconds(100);
    v[4] = samplePins();
    delay(1);
    v[5] = samplePins();
    delay(4);
    v[6] = samplePins();
    delay(5);
    v[7] = samplePins();
    delay(10);
    v[8] = samplePins();
    delay(20);
    v[9] = samplePins();
    Serial.print(F("TIM "));
    Serial.print(n);
    Serial.print(' ');
    for (uint8_t x : v) Serial.print(x, HEX);
    Serial.println();
  }
}

// On the panel, a released BL line can stay high for tens of ms. Separate
// drives, then require a sustained high over a full 20 ms window. Leave all
// BL pins high impedance. Keep servicing serial and lamp deadlines meanwhile.
void scan(uint32_t now) {
  const Group &group = groups[stepIndex / 2];
  if (!driving) {
    if (now - lastScan < settleMs) return;
    activeDrive = (stepIndex & 1) ? group.yellow : group.brown;
    drive(activeDrive);
    activeMask = 15;
    lastScan = now;
    driving = true;
    return;
  }
  if (now == lastScan) return;
  activeMask &= samplePins();
  if (now - lastScan < holdMs) return;
  activeDrive = 0;
  drive(0);
  lastScan = now;
  driving = false;
  if (!(stepIndex & 1)) {
    brown = activeMask;
  } else {
    for (uint8_t i = 0; i < 4; ++i) {
      stable[group.switchId[i] - 1] = bitRead(brown, i) | (bitRead(activeMask, i) << 1);
    }
  }
  if (++stepIndex == 6) {
    scanComplete = true;
    stepIndex = 0;
  }
}

void report(uint8_t i) {
  Serial.print(F("SW"));
  Serial.print(i + 1);
  Serial.print(F(": "));
  switch (frame[i]) {
    case HORIZONTAL: Serial.println(F("Left or Right")); break;
    case DOWN:       Serial.println(F("Down")); break;
    case UP:         Serial.println(F("Up")); break;
    default:         Serial.println(F("Invalid")); break;  // Both active or unstable.
  }
}

void statusLine() {
  Serial.print(F("UD1 STATE "));
  for (uint8_t i = 0; i < 8; ++i) {
    Serial.write(!(UD_CHANNELS & bit(i)) ? '-' : !initialized ? '?' : modes[i]);
  }
  Serial.print(UD_SCAN && initialized ? F(" 1 ") : F(" 0 "));
  // Instantaneous BL1..4. Without a selected drive these are not switch positions.
  for (uint8_t pin : sensePins) Serial.write(digitalRead(pin) ? '1' : '0');
  Serial.println();
  lastStatus = millis();
}

void serviceLamps(uint32_t now) {
  uint8_t next = 0;
  for (uint8_t i = 0; i < 8; ++i) {
    const uint32_t age = now - started[i];
    if (UD_PAIR && age >= 1600) recentChannels &= ~bit(i);
    if (now - refreshed[i] >= leaseMs || (modes[i] == 'P' && age >= activePulseMs))
      modes[i] = '0';
    if (modes[i] == '1' || modes[i] == 'P' || (modes[i] == 'B' && age % 1600 < 800))
      next |= bit(i);
  }
  if (lit != next) {
    lit = next;
    drive(activeDrive);
    lastStatus = now - 500;
  }
}

void executeLine(uint32_t now) {
  if (!strcmp(commandLine, "UD1 STATUS")) {
    Serial.println(F("UD1 OK STATUS"));
    statusLine();
    return;
  }
  if (UD_WAIT && !initialized) {
    if (strcmp(commandLine, "UD1 SCAN")) {
      Serial.println(F("UD1 ERR LOCKED"));
      return;
    }
    startBus();
    lastScan = lastReport = now;
    Serial.println(F("UD1 OK SCAN"));
    statusLine();
    return;
  }
  if (!strcmp(commandLine, "UD1 STOP")) {
    stepChannel = 0;
    memset(modes, '0', sizeof modes);
    lit = 0;
    startBus();
    drive(activeDrive);
    Serial.println(F("UD1 OK STOP"));
    statusLine();
    return;
  }
  // Four distinct channels share one latch update and a 30 ms deadline.
  if (UD_QUAD && lengthUsed == 16 && !strncmp(commandLine, "UD1 QUAD ", 9)) {
    uint8_t mask = 0;
    for (uint8_t offset = 9; offset <= 15; offset += 2) {
      const char digit = commandLine[offset];
      if (commandLine[offset - 1] != ' ' || digit < '1' || digit > '8' ||
          (mask & bit(digit - '1'))) {
        Serial.println(F("UD1 ERR SYNTAX"));
        return;
      }
      mask |= bit(digit - '1');
    }
    if ((startedOnce && now - lastStart < 400) || (mask & recentChannels)) {
      Serial.println(F("UD1 ERR RATE"));
      return;
    }
    if (lit || !initialized) {
      Serial.println(F("UD1 ERR BUSY"));
      return;
    }
    activePulseMs = 30;
    startedOnce = true;
    lastStart = now;
    recentChannels |= mask;
    for (uint8_t k = 0; k < 8; ++k) {
      if (!(mask & bit(k))) continue;
      modes[k] = 'P';
      started[k] = refreshed[k] = now;
    }
    serviceLamps(now);
    Serial.print(F("UD1 OK "));
    Serial.print(commandLine + 9);
    Serial.println(F(" P"));
    statusLine();
    return;
  }
  const bool duo = UD_BURST && lengthUsed == 11 && !strncmp(commandLine, "UD1 DUO ", 8);
  const bool legacyPair = UD_PAIR && lengthUsed == 12 && !strncmp(commandLine, "UD1 PAIR ", 9);
  const char first = (duo || legacyPair) ? commandLine[lengthUsed - 3] : 0;
  const bool pair = first >= '1' && first <= '8' && commandLine[lengthUsed - 2] == ' ';
  const char digit = commandLine[lengthUsed - 1];
  commandLine[lengthUsed - 1] = 0;
  char mode = pair ? 'P' : 0;
  const bool tap = UD_BURST && !strcmp(commandLine, "UD1 TAP ");
  const bool step = UD_PAIR && !strcmp(commandLine, "UD1 STEP ");
  const bool follow = UD_PAIR && !strcmp(commandLine, "UD1 NEXT ");
  if (step || follow || tap) mode = 'P';
  if (!strcmp(commandLine, "UD1 PULSE ")) mode = 'P';
  if (!strcmp(commandLine, "UD1 OFF ")) mode = '0';
  if (!strcmp(commandLine, "UD1 ON ")) mode = '1';
  if (!strcmp(commandLine, "UD1 BLINK ")) mode = 'B';
  if (!mode || digit < '1' || digit > '8' || (pair && digit == first)) {
    Serial.println(F("UD1 ERR SYNTAX"));
    return;
  }
  const uint8_t i = digit - '1';
  if (!(UD_CHANNELS & bit(i)) || (!UD_RUN && (mode == '1' || mode == 'B')) ||
      (UD_BURST && mode != '0' && !tap && !duo)) {
    Serial.println(F("UD1 ERR LOCKED"));
    return;
  }
  if (mode != '0') {
    if (modes[i] == mode && mode != 'P') {
      refreshed[i] = now;
    } else {
      // The short-pulse build budgets 120 lamp-ms per 400 ms slot.
      // Both builds require 1600 ms between starts on each channel.
      const uint32_t elapsed = now - lastStart;
      const bool lateOrEarly = follow
        ? !stepChannel || stepChannel == i + 1 || elapsed < 750 || elapsed > 950
        : startedOnce && elapsed < (UD_BURST ? 400 : UD_PAIR ? 1600 : 1500);
      if (lateOrEarly || (UD_PAIR && (recentChannels & bit(i))) ||
          (pair && (recentChannels & bit(first - '1')))) {
        Serial.println(F("UD1 ERR RATE"));
        return;
      }
      for (uint8_t k = 0; k < 8; ++k) {
        if (modes[k] != '0' && (!UD_RUN || mode == 'P' || modes[k] == 'P')) {
          Serial.println(F("UD1 ERR BUSY"));
          return;
        }
      }
      startBus();
      startedOnce = true;
      if (UD_BURST) activePulseMs = pair ? 60 : 120;
      if (!follow) lastStart = now;
      stepChannel = step ? i + 1 : 0;
      if (UD_PAIR) recentChannels |= bit(i);
      started[i] = refreshed[i] = now;
    }
  }
  if (pair) {
    const uint8_t other = first - '1';
    recentChannels |= bit(other);
    modes[other] = 'P';
    started[other] = refreshed[other] = now;
  }
  modes[i] = mode;
  serviceLamps(now);
  Serial.print(F("UD1 OK "));
  if (pair) {
    Serial.write(first);
    Serial.write(' ');
  }
  Serial.write(digit);
  Serial.write(' ');
  Serial.println(mode);
  statusLine();
}

void receive(uint32_t now) {
  if (lengthUsed && now - lastByte > 350) discard = true;
  if (!Serial.available() || Serial.availableForWrite() < 48) return;
  const int c = Serial.read();
  lastByte = now;
  if (c == '\n') {
    commandLine[lengthUsed] = 0;
    if (discard || !lengthUsed) Serial.println(F("UD1 ERR SYNTAX"));
    else executeLine(now);
    discard = false;
    lengthUsed = 0;
  } else if (c < 32 || c > 126 || lengthUsed >= sizeof(commandLine) - 1) {
    discard = true;
  } else if (!discard) {
    commandLine[lengthUsed++] = c;
  }
}

void setup() {
  memset(modes, '0', sizeof modes);
  for (uint8_t pin : sensePins) pinMode(pin, INPUT);
  Serial.begin(115200);
  if (UD_SCAN && !UD_WAIT) startBus();
  lastScan = lastReport = millis();
  statusLine();
}

void loop() {
  if (UD_TIMING) {
    timingTrace();
    return;
  }
  const uint32_t now = millis();
  serviceLamps(now);
  receive(now);
  if (UD_SCAN && initialized) scan(now);
  if (UD_SCAN && scanComplete && now - lastReport >= reportMs && nextLine == switchCount) {
    lastReport = now;
    for (uint8_t i = 0; i < switchCount; ++i) frame[i] = stable[i];
    nextLine = 0;
  }
  if (nextLine < switchCount && Serial.availableForWrite() >= 22) report(nextLine++);
  if (millis() - lastStatus >= 500 && Serial.availableForWrite() >= 30) statusLine();
}
