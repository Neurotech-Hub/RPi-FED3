/*
  Feeding experimentation device 3 (FED3)
  RPi-Bandit — dual-FED coordination sketch

  Based on the stock Bandit example (probabilistic reversal / 2-armed bandit).
  Adds a line-oriented USB serial protocol so a Raspberry Pi can:
    - assign / identify the device
    - set RTC time
    - start / stop the session
    - change task parameters at runtime

  Requires the FED3 Arduino library:
    https://github.com/KravitzLabDevices/FED3_library

  Protocol summary (newline-terminated, ASCII):
    HELLO [role]          -> ACK HELLO role=<role> fed=<n> sketch=RPi-Bandit
    PING                  -> PONG
    START                 -> ACK START
    STOP                  -> ACK STOP
    STATUS                -> STATUS ...
    SET_TIME Y M D h m s  -> ACK SET_TIME Y M D h m s   (Pi local wall clock)
    SET <key> <value>     -> ACK SET <key> <value>
    GET <key>             -> GET <key> <value>
    FEED                  -> ACK FEED, then motor dispense; EVT FEED when done

  SET keys: prob_left, prob_right, pelletsToSwitch, timeoutIncorrect,
            allowBlockRepeat (0/1), role

  Event lines (FED -> host):
    EVT LEFT reward=0|1          (session running)
    EVT RIGHT reward=0|1         (session running)
    EVT BLOCK_SWITCH ...         (session running)
    EVT FEED                     (after host FEED command completes)

  Original Bandit by alexxai@wustl.edu, meaghan.creed@wustl.edu,
  alegariamacal@wustl.edu.

  RPi-Bandit dual-FED serial control extensions by Matt Gaidica
  (gaidica@wustl.edu), Neurotech Hub.

  Released under Creative Commons Attribution-ShareAlike 3.0.
*/

#include <FED3.h>
#include "RTClib.h"

// RTC object lives in the FED3 library (FED3.cpp); expose it for SET_TIME.
extern RTC_PCF8523 rtc;

String sketch = "RPi-Bandit";
FED3 fed3(sketch);

// Task variables (same semantics as stock Bandit)
int pellet_counter = 0;
int timeoutIncorrect = 10;
int probs[2] = {80, 20};
int new_prob = 0;
String last_poke = "";

// Serial / session control
bool sessionRunning = false;
String deviceRole = "unassigned";
const unsigned long SERIAL_BAUD = 9600;
const size_t CMD_BUF_LEN = 96;
char cmdBuf[CMD_BUF_LEN];
size_t cmdLen = 0;

void signalAck(bool ok = true) {
  if (ok) {
    fed3.pixelsOn(0, 32, 0, 0);   // green flash
    fed3.Click();
    delay(80);
    fed3.pixelsOff();
  } else {
    fed3.pixelsOn(32, 0, 0, 0);   // red flash
    fed3.Tone(300, 120);
    delay(80);
    fed3.pixelsOff();
  }
}

void signalConnected() {
  // Distinct connect cue: blue wipe-ish pulse + short tone
  fed3.pixelsOn(0, 0, 48, 0);
  fed3.Tone(1200, 80);
  delay(120);
  fed3.pixelsOff();
  delay(60);
  fed3.pixelsOn(0, 0, 48, 0);
  delay(120);
  fed3.pixelsOff();
}

void emitStatus() {
  Serial.print(F("STATUS role="));
  Serial.print(deviceRole);
  Serial.print(F(" fed="));
  Serial.print(fed3.FED);
  Serial.print(F(" running="));
  Serial.print(sessionRunning ? 1 : 0);
  Serial.print(F(" prob_left="));
  Serial.print(fed3.prob_left);
  Serial.print(F(" prob_right="));
  Serial.print(fed3.prob_right);
  Serial.print(F(" pelletsToSwitch="));
  Serial.print(fed3.pelletsToSwitch);
  Serial.print(F(" block_pellets="));
  Serial.print(pellet_counter);
  Serial.print(F(" timeoutIncorrect="));
  Serial.print(timeoutIncorrect);
  Serial.print(F(" allowBlockRepeat="));
  Serial.print(fed3.allowBlockRepeat ? 1 : 0);
  Serial.print(F(" unixtime="));
  Serial.println(fed3.unixtime);
}

bool parseIntToken(const String &s, int &out) {
  if (s.length() == 0) return false;
  out = s.toInt();
  return true;
}

bool parseBoolToken(const String &s, bool &out) {
  if (s == "1" || s.equalsIgnoreCase("true") || s.equalsIgnoreCase("on")) {
    out = true;
    return true;
  }
  if (s == "0" || s.equalsIgnoreCase("false") || s.equalsIgnoreCase("off")) {
    out = false;
    return true;
  }
  return false;
}

void handleSet(const String &key, const String &val) {
  int n = 0;
  bool b = false;

  if (key == "prob_left") {
    if (!parseIntToken(val, n) || n < 0 || n > 100) {
      Serial.println(F("ERR SET prob_left invalid"));
      signalAck(false);
      return;
    }
    fed3.prob_left = n;
  } else if (key == "prob_right") {
    if (!parseIntToken(val, n) || n < 0 || n > 100) {
      Serial.println(F("ERR SET prob_right invalid"));
      signalAck(false);
      return;
    }
    fed3.prob_right = n;
  } else if (key == "pelletsToSwitch") {
    if (!parseIntToken(val, n) || n < 1) {
      Serial.println(F("ERR SET pelletsToSwitch invalid"));
      signalAck(false);
      return;
    }
    fed3.pelletsToSwitch = n;
  } else if (key == "timeoutIncorrect") {
    if (!parseIntToken(val, n) || n < 0) {
      Serial.println(F("ERR SET timeoutIncorrect invalid"));
      signalAck(false);
      return;
    }
    timeoutIncorrect = n;
  } else if (key == "allowBlockRepeat") {
    if (!parseBoolToken(val, b)) {
      Serial.println(F("ERR SET allowBlockRepeat invalid"));
      signalAck(false);
      return;
    }
    fed3.allowBlockRepeat = b;
  } else if (key == "role") {
    deviceRole = val;
  } else {
    Serial.print(F("ERR SET unknown key "));
    Serial.println(key);
    signalAck(false);
    return;
  }

  Serial.print(F("ACK SET "));
  Serial.print(key);
  Serial.print(' ');
  Serial.println(val);
  signalAck(true);
}

void handleGet(const String &key) {
  if (key == "prob_left") {
    Serial.print(F("GET prob_left "));
    Serial.println(fed3.prob_left);
  } else if (key == "prob_right") {
    Serial.print(F("GET prob_right "));
    Serial.println(fed3.prob_right);
  } else if (key == "pelletsToSwitch") {
    Serial.print(F("GET pelletsToSwitch "));
    Serial.println(fed3.pelletsToSwitch);
  } else if (key == "timeoutIncorrect") {
    Serial.print(F("GET timeoutIncorrect "));
    Serial.println(timeoutIncorrect);
  } else if (key == "allowBlockRepeat") {
    Serial.print(F("GET allowBlockRepeat "));
    Serial.println(fed3.allowBlockRepeat ? 1 : 0);
  } else if (key == "role") {
    Serial.print(F("GET role "));
    Serial.println(deviceRole);
  } else if (key == "block_pellets") {
    Serial.print(F("GET block_pellets "));
    Serial.println(pellet_counter);
  } else {
    Serial.print(F("ERR GET unknown key "));
    Serial.println(key);
    signalAck(false);
    return;
  }
}

void handleCommand(String line) {
  line.trim();
  if (line.length() == 0) return;

  // Split into up to 3 tokens: CMD [ARG1] [ARG2...]
  int sp1 = line.indexOf(' ');
  String cmd = (sp1 < 0) ? line : line.substring(0, sp1);
  String rest = (sp1 < 0) ? "" : line.substring(sp1 + 1);
  rest.trim();
  cmd.toUpperCase();

  if (cmd == "HELLO") {
    if (rest.length() > 0) deviceRole = rest;
    Serial.print(F("ACK HELLO role="));
    Serial.print(deviceRole);
    Serial.print(F(" fed="));
    Serial.print(fed3.FED);
    Serial.println(F(" sketch=RPi-Bandit"));
    signalConnected();
    return;
  }

  if (cmd == "PING") {
    Serial.println(F("PONG"));
    return;
  }

  if (cmd == "START") {
    // Fresh block for this session — avoid an immediate EVT BLOCK_SWITCH from
    // a leftover pellet_counter matching pelletsToSwitch after a prior run.
    pellet_counter = 0;
    fed3.BlockPelletCount = 0;
    sessionRunning = true;
    Serial.println(F("ACK START"));
    signalAck(true);
    return;
  }

  if (cmd == "STOP") {
    sessionRunning = false;
    Serial.println(F("ACK STOP"));
    signalAck(true);
    return;
  }

  if (cmd == "STATUS") {
    emitStatus();
    return;
  }

  if (cmd == "FEED") {
    // ACK first so the host knows the command was accepted before the motor
    // draws current (useful for USB overcurrent / hub drop testing).
    Serial.println(F("ACK FEED"));
    signalAck(true);
    fed3.Feed();  // blocks until pellet taken or retrieval timeout (~60s)
    Serial.println(F("EVT FEED"));
    return;
  }

  if (cmd == "SET_TIME") {
    // Pi local wall clock: SET_TIME YYYY MM DD HH MM SS
    // Stored on the RTC as lab-local time (FED convention), not UTC.
    int y = 0, mo = 0, d = 0, h = 0, mi = 0, s = 0;
    int n = sscanf(rest.c_str(), "%d %d %d %d %d %d", &y, &mo, &d, &h, &mi, &s);
    if (n != 6 || y < 2020 || y > 2099 || mo < 1 || mo > 12 || d < 1 || d > 31 ||
        h < 0 || h > 23 || mi < 0 || mi > 59 || s < 0 || s > 59) {
      Serial.println(F("ERR SET_TIME usage: SET_TIME YYYY MM DD HH MM SS"));
      signalAck(false);
      return;
    }
    rtc.adjust(DateTime(y, mo, d, h, mi, s));
    Serial.print(F("ACK SET_TIME "));
    Serial.print(y);
    Serial.print(' ');
    Serial.print(mo);
    Serial.print(' ');
    Serial.print(d);
    Serial.print(' ');
    Serial.print(h);
    Serial.print(' ');
    Serial.print(mi);
    Serial.print(' ');
    Serial.println(s);
    signalAck(true);
    return;
  }

  if (cmd == "SET") {
    int sp = rest.indexOf(' ');
    if (sp < 0) {
      Serial.println(F("ERR SET usage: SET <key> <value>"));
      signalAck(false);
      return;
    }
    String key = rest.substring(0, sp);
    String val = rest.substring(sp + 1);
    val.trim();
    handleSet(key, val);
    return;
  }

  if (cmd == "GET") {
    if (rest.length() == 0) {
      Serial.println(F("ERR GET usage: GET <key>"));
      signalAck(false);
      return;
    }
    handleGet(rest);
    return;
  }

  Serial.print(F("ERR unknown command "));
  Serial.println(cmd);
  signalAck(false);
}

void pollSerial() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      cmdBuf[cmdLen] = '\0';
      handleCommand(String(cmdBuf));
      cmdLen = 0;
      continue;
    }
    if (cmdLen < CMD_BUF_LEN - 1) {
      cmdBuf[cmdLen++] = c;
    } else {
      // Overflow: drop line
      cmdLen = 0;
      Serial.println(F("ERR line too long"));
    }
  }
}

void maybeSwitchBlock() {
  // Same block-switch logic as stock Bandit; emit an event when it fires.
  if (pellet_counter != fed3.pelletsToSwitch) return;

  pellet_counter = 0;
  new_prob = probs[random(0, 2)];
  if (!fed3.allowBlockRepeat) {
    while (new_prob == fed3.prob_left) {
      new_prob = probs[random(0, 2)];
    }
  }
  fed3.prob_left = new_prob;
  fed3.prob_right = 100 - fed3.prob_left;

  Serial.print(F("EVT BLOCK_SWITCH prob_left="));
  Serial.print(fed3.prob_left);
  Serial.print(F(" prob_right="));
  Serial.println(fed3.prob_right);
}

void setup() {
  fed3.countAllPokes = false;
  fed3.pelletsToSwitch = 30;
  fed3.prob_left = 80;
  fed3.prob_right = 20;
  fed3.allowBlockRepeat = false;
  fed3.disableSleep();  // keep USB serial alive for Pi control
  fed3.begin();

  // Native USB on Feather M0 can take a moment after reset
  delay(500);
  Serial.println(F("EVT BOOT sketch=RPi-Bandit"));
}

void loop() {
  pollSerial();
  fed3.run();

  if (!sessionRunning) {
    return;
  }

  maybeSwitchBlock();

  // Left poke
  if (fed3.Left) {
    fed3.BlockPelletCount = pellet_counter;
    fed3.logLeftPoke();
    delay(1000);
    if (random(100) < fed3.prob_left) {
      fed3.ConditionedStimulus();
      fed3.Feed();
      pellet_counter++;
      Serial.println(F("EVT LEFT reward=1"));
    } else {
      fed3.Tone(300, 600);
      fed3.Timeout(timeoutIncorrect, true, true);
      Serial.println(F("EVT LEFT reward=0"));
    }
    last_poke = "Left";
  }

  // Right poke
  if (fed3.Right) {
    fed3.BlockPelletCount = pellet_counter;
    fed3.logRightPoke();
    delay(1000);
    if (random(100) < fed3.prob_right) {
      fed3.ConditionedStimulus();
      fed3.Feed();
      pellet_counter++;
      Serial.println(F("EVT RIGHT reward=1"));
    } else {
      fed3.Tone(300, 600);
      fed3.Timeout(timeoutIncorrect, true, true);
      Serial.println(F("EVT RIGHT reward=0"));
    }
    last_poke = "Right";
  }
}
