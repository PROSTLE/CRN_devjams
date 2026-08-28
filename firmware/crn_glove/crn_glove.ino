/*
 * crn_glove.ino — CRN Glove firmware (Section 6).
 *
 * Protocol (do not add message types beyond these two):
 *   1) One-time calibration line:  CALIBRATE,<b1>,<b2>,<b3>,<b4>
 *   2) Telemetry, every 200ms (5Hz):  HRV,Fidget,Clench,Composite,BPM,SDNN
 *
 * Baud 9600, USB only, no wireless/Bluetooth.
 *
 * ENVIRONMENT NOTE: this firmware has NOT been flashed to or run on real
 * Arduino/MAX30102/MPU6050/flex-sensor hardware in the environment this
 * scaffold was generated in — there is no physical device here. It is
 * written to the letter of Section 6's protocol and sensor formulas, and
 * should be treated as unverified until the Section 19 30-minute soak
 * test is actually run on real hardware, per Section 16's explicit
 * requirement (this is called out as an open risk in the source docs,
 * not something to wave off with a code review).
 *
 * Library dependencies (install via Arduino Library Manager):
 *   - SparkFun MAX3010x Pulse and Proximity Sensor Library (MAX30102)
 *   - MPU6050 (e.g. Electronic Cats / Jeff Rowberg's I2Cdev + MPU6050)
 */

#include <Wire.h>
#include "MAX30105.h"      // SparkFun MAX3010x library (works with MAX30102)
#include "heartRate.h"
#include <MPU6050.h>

// ---------------------------------------------------------------------
// Config constants — mirror backend/config.py where the same threshold
// is used on both sides of the serial link (e.g. spike rejection delta).
// ---------------------------------------------------------------------
const unsigned long EMIT_INTERVAL_MS = 200;       // 5 Hz
const unsigned long HRV_WINDOW_MS = 30000;        // 30s rolling SDNN window
const unsigned long CALIBRATION_WINDOW_MS = 30000; // 30s relaxed-hand baseline
const float SPIKE_REJECTION_DELTA = 0.4;          // |current - prev| > this -> hold previous
const int ROLLING_AVG_SAMPLES = 5;                // 5-sample rolling average per flex sensor
const int NUM_FLEX_SENSORS = 4;
const int FLEX_PINS[NUM_FLEX_SENSORS] = {A0, A1, A2, A3};

MAX30105 particleSensor;
MPU6050 mpu;

// Flex sensor calibration baselines (from the 30s relaxed-hand window)
float flexBaseline[NUM_FLEX_SENSORS];
float flexMax[NUM_FLEX_SENSORS];
bool calibrationSent = false;

// Rolling buffers for flex-sensor noise mitigation
float flexRollingBuffer[NUM_FLEX_SENSORS][ROLLING_AVG_SAMPLES];
int flexRollingIndex[NUM_FLEX_SENSORS] = {0, 0, 0, 0};
float flexPrevValue[NUM_FLEX_SENSORS] = {0, 0, 0, 0};

// HRV / SDNN rolling window (IBI = inter-beat interval, ms)
const int MAX_IBI_SAMPLES = 60; // generous cap for a 30s window at typical HR
unsigned long ibiBuffer[MAX_IBI_SAMPLES];
int ibiCount = 0;
unsigned long lastBeatMs = 0;
int currentBPM = 0;

unsigned long lastEmitMs = 0;
unsigned long startMs = 0;

void setup() {
  Serial.begin(9600);
  Wire.begin();

  particleSensor.begin(Wire, I2C_SPEED_FAST);
  particleSensor.setup(); // default MAX30105 config; sample rate configured below
  particleSensor.setPulseAmplitudeRed(0x0A);
  particleSensor.setPulseAmplitudeGreen(0);

  mpu.initialize();

  for (int i = 0; i < NUM_FLEX_SENSORS; i++) {
    pinMode(FLEX_PINS[i], INPUT);
    for (int j = 0; j < ROLLING_AVG_SAMPLES; j++) flexRollingBuffer[i][j] = 0;
  }

  startMs = millis();
  runCalibration();
}

// -----------------------------------------------------------------------
// Calibration — 30s relaxed-hand baseline per flex sensor. Emits exactly
// one CALIBRATE line, then telemetry begins.
// -----------------------------------------------------------------------
void runCalibration() {
  unsigned long calStart = millis();
  float sum[NUM_FLEX_SENSORS] = {0, 0, 0, 0};
  float minVal[NUM_FLEX_SENSORS] = {1023, 1023, 1023, 1023};
  float maxVal[NUM_FLEX_SENSORS] = {0, 0, 0, 0};
  long samples = 0;

  while (millis() - calStart < CALIBRATION_WINDOW_MS) {
    for (int i = 0; i < NUM_FLEX_SENSORS; i++) {
      int raw = analogRead(FLEX_PINS[i]);
      sum[i] += raw;
      if (raw < minVal[i]) minVal[i] = raw;
      if (raw > maxVal[i]) maxVal[i] = raw;
    }
    samples++;
    delay(20);
  }

  Serial.print("CALIBRATE");
  for (int i = 0; i < NUM_FLEX_SENSORS; i++) {
    flexBaseline[i] = sum[i] / max(1L, samples);
    // "max" in the (ADC - baseline) / (max - baseline) formula is the
    // observed relaxed-hand ceiling from calibration, guarded against a
    // degenerate zero-range window.
    flexMax[i] = (maxVal[i] > flexBaseline[i]) ? maxVal[i] : (flexBaseline[i] + 1.0);
    Serial.print(",");
    Serial.print(flexBaseline[i], 2);
  }
  Serial.println();
  calibrationSent = true;
}

// -----------------------------------------------------------------------
// Clench score — per-sensor: (ADC - baseline) / (max - baseline), with
// 5-sample rolling average and spike rejection applied BEFORE normalization.
// -----------------------------------------------------------------------
float readClenchScore() {
  float total = 0;
  for (int i = 0; i < NUM_FLEX_SENSORS; i++) {
    int raw = analogRead(FLEX_PINS[i]);
    float normalized = (raw - flexBaseline[i]) / (flexMax[i] - flexBaseline[i]);

    // Spike rejection: |current - prev| > 0.4 -> hold previous value.
    if (abs(normalized - flexPrevValue[i]) > SPIKE_REJECTION_DELTA) {
      normalized = flexPrevValue[i];
    } else {
      flexPrevValue[i] = normalized;
    }

    // 5-sample rolling average.
    flexRollingBuffer[i][flexRollingIndex[i]] = normalized;
    flexRollingIndex[i] = (flexRollingIndex[i] + 1) % ROLLING_AVG_SAMPLES;
    float avg = 0;
    for (int j = 0; j < ROLLING_AVG_SAMPLES; j++) avg += flexRollingBuffer[i][j];
    avg /= ROLLING_AVG_SAMPLES;

    total += constrain(avg, 0.0, 1.0);
  }
  return total / NUM_FLEX_SENSORS; // mean normalized ADC across the 4 sensors
}

// -----------------------------------------------------------------------
// Fidget score — RMS of MPU6050 accelerometer magnitude over the 200ms
// window since the last emit.
// -----------------------------------------------------------------------
float readFidgetScore() {
  int16_t ax, ay, az;
  const int SAMPLES = 10; // sample repeatedly across the 200ms tick
  float sumSquares = 0;
  for (int i = 0; i < SAMPLES; i++) {
    mpu.getAcceleration(&ax, &ay, &az);
    float mag = sqrt((float)ax * ax + (float)ay * ay + (float)az * az) / 16384.0; // g's, +-2g range
    sumSquares += mag * mag;
    delay(EMIT_INTERVAL_MS / SAMPLES);
  }
  float rms = sqrt(sumSquares / SAMPLES);
  // Normalize to [0,1] against a practical resting/typical-fidget range;
  // # TODO(clarify): Section 6 specifies "RMS of MPU6050 accelerometer
  // magnitude over a 200ms window, [0,1]" but not the exact normalization
  // constant mapping raw RMS-of-g's to [0,1] — using a conservative
  // divisor (2.0g) so typical hand stillness reads near 0 and vigorous
  // fidgeting saturates near 1, calibrated by eye rather than a
  // documented constant. Flagging per Section 17.
  return constrain(rms / 2.0, 0.0, 1.0);
}

// -----------------------------------------------------------------------
// HRV tension — normalized inverse SDNN over a 30s rolling window.
// -----------------------------------------------------------------------
void recordBeatIfDetected() {
  long irValue = particleSensor.getIR();
  if (checkForBeat(irValue)) {
    unsigned long now = millis();
    if (lastBeatMs != 0) {
      unsigned long ibi = now - lastBeatMs;
      if (ibi > 300 && ibi < 2000) { // plausible human IBI range (30-200bpm)
        if (ibiCount < MAX_IBI_SAMPLES) {
          ibiBuffer[ibiCount++] = ibi;
        } else {
          // shift buffer (drop oldest) to keep a genuine rolling window
          for (int i = 1; i < MAX_IBI_SAMPLES; i++) ibiBuffer[i - 1] = ibiBuffer[i];
          ibiBuffer[MAX_IBI_SAMPLES - 1] = ibi;
        }
        currentBPM = 60000 / ibi;
      }
    }
    lastBeatMs = now;
  }
}

float computeSDNN() {
  if (ibiCount < 2) return 0.0;
  float mean = 0;
  for (int i = 0; i < ibiCount; i++) mean += ibiBuffer[i];
  mean /= ibiCount;
  float variance = 0;
  for (int i = 0; i < ibiCount; i++) {
    float d = ibiBuffer[i] - mean;
    variance += d * d;
  }
  variance /= ibiCount;
  return sqrt(variance); // ms
}

float computeHRVTension(float sdnn) {
  // "normalized inverse SDNN ... [0,1], high = autonomic stress load"
  //
  // CALIBRATED AGAINST REAL DATA (2026-08).
  // These were previously 20.0 / 100.0 — a flagged guess, since Section 6
  // gives the formula's shape but not its constants. They are now the p1-p99
  // of 30-second-window SDNN measured over 21,592 windows from 9 healthy
  // ADULT subjects aged 24-55 (PhysioNet "RR interval time series from
  // healthy subjects"). See backend/ml/validation/hrv_reference.py and its
  // JSON report; re-run it to reproduce these numbers.
  //
  // The old range clipped 13.61% of real adult windows to a rail (8.14% stuck
  // at hrv_tension = 1.0, 5.46% at 0.0). That is the worst possible place to
  // lose resolution: the low-SDNN end is exactly the high-load state the
  // system exists to notice. The calibrated range clips 2.20%.
  //
  // NOTE: widening this changes what any hrv_tension THRESHOLD means in
  // milliseconds. See SUPPRESSION_HRV_MIN in backend/config.py — that
  // interaction is documented there and was deliberately not resolved here.
  const float SDNN_LOW = 12.0;   // ms, real adult p1  — low HRV -> high tension
  const float SDNN_HIGH = 150.0; // ms, real adult p99 — high HRV -> low tension
  float clamped = constrain(sdnn, SDNN_LOW, SDNN_HIGH);
  return 1.0 - ((clamped - SDNN_LOW) / (SDNN_HIGH - SDNN_LOW));
}

void loop() {
  recordBeatIfDetected();

  unsigned long now = millis();
  if (now - lastEmitMs < EMIT_INTERVAL_MS) {
    return;
  }
  lastEmitMs = now;

  float clench = readClenchScore();
  float fidget = readFidgetScore(); // this call itself spans ~200ms via its internal sampling loop
  float sdnn = computeSDNN();
  float hrv = computeHRVTension(sdnn);

  // Composite computed ON-DEVICE per Section 6's exact formula.
  float composite = constrain(0.40 * hrv + 0.35 * clench + 0.25 * fidget, 0.0, 1.0);

  Serial.print("HRV,");
  Serial.print(hrv, 3);
  Serial.print(",");
  Serial.print(fidget, 3);
  Serial.print(",");
  Serial.print(clench, 3);
  Serial.print(",");
  Serial.print(composite, 3);
  Serial.print(",");
  Serial.print(currentBPM);
  Serial.print(",");
  Serial.println(sdnn, 2);
}
