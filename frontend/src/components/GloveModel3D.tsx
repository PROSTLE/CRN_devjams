import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

import { CHANNEL_COLORS, SignalFrame } from "../lib/signals";

/**
 * components/GloveModel3D.tsx — the CRN Glove, in 3D, driven by signal.
 *
 * WHAT THE GEOMETRY MEANS
 * -----------------------
 * This is not decoration with a data readout bolted on. Every moving part
 * is a channel:
 *
 *   finger curl        clench score (4× flex sensors)
 *   whole-hand jitter  fidget score (MPU6050 accelerometer RMS)
 *   fingertip pulse    PPG at the MAX30102, rate scaled by BPM
 *   node brightness    that sensor's current normalised value
 *   travelling sparks  telemetry moving sensor -> Nano -> USB, one packet
 *                      per emitted frame at the real 5 Hz firmware rate
 *
 * ANATOMY
 * -------
 * A fingerless glove, built to the bill of materials in docs/BOM.md: a
 * leather shell over the back of the hand and the PROXIMAL phalanx of
 * each finger only, ending in a rolled cuff just past the first knuckle,
 * with the middle and distal phalanges bare. Four 2.2" flex sensors run
 * along the dorsal surface of the gloved finger sections, the MAX30102
 * sits at the index fingertip, the MPU6050 in the wrist pocket, and the
 * Nano at the wrist with every trace running back to it.
 *
 * Fingers are tapered cylinders with spherical tips and nails rather than
 * boxes, splayed and given a resting curl, because a hand that reads as a
 * hand is the whole point of showing one — an abstract diagram would have
 * been cheaper and would not have told anyone where the sensors sit.
 *
 * THE ONE PLACE THIS COULD LIE, AND WHAT IT DOES INSTEAD
 * -----------------------------------------------------
 * Four separately-lit finger sensors are a much better-looking
 * visualisation than four identical ones. But the real firmware transmits
 * the MEAN of the four flex sensors as a single `Clench` field and never
 * sends them individually (Section 6) — so in live mode there is no
 * per-finger data to show.
 *
 * So: in live mode all four strips are driven from the single aggregate
 * value, they are visibly identical, and the caption says so. Per-finger
 * variation appears only in demo mode, where the whole frame is already
 * labelled synthetic. Making the live view look busier by giving each
 * finger its own invented number is precisely the fabrication Section 0.1
 * prohibits, and it would be invisible to anyone watching.
 */

export interface GloveModel3DProps {
  frame: SignalFrame | null;
  /** Whether a real glove is attached. Drives the disconnected state. */
  connected: boolean;
  className?: string;
}

const SIG = CHANNEL_COLORS;

// ---------------------------------------------------------------------------
// Materials. Defined once and shared — a fresh material per mesh would
// mean dozens of shader programs for what is really four surfaces.
// ---------------------------------------------------------------------------

function useMaterials() {
  return useMemo(() => {
    // envMapIntensity is held low on the leather deliberately. The room
    // environment is what gives the shell its soft highlight, but at full
    // strength it lifts black leather to mid-grey plastic — which is what
    // the first pass of this model actually looked like.
    const leather = new THREE.MeshPhysicalMaterial({
      color: "#0C0D10",
      roughness: 0.48,
      metalness: 0.0,
      // Leather is matte but not dead: a weak clearcoat gives it the soft
      // broad highlight that separates it from black plastic.
      clearcoat: 0.28,
      clearcoatRoughness: 0.72,
      sheen: 0.3,
      sheenColor: new THREE.Color("#2A2E38"),
      envMapIntensity: 0.3,
    });
    const leatherPanel = new THREE.MeshPhysicalMaterial({
      color: "#131418",
      roughness: 0.4,
      clearcoat: 0.35,
      clearcoatRoughness: 0.6,
      envMapIntensity: 0.4,
    });
    const skin = new THREE.MeshPhysicalMaterial({
      color: "#D69B76",
      roughness: 0.7,
      clearcoat: 0.16,
      clearcoatRoughness: 0.62,
      sheen: 0.4,
      sheenColor: new THREE.Color("#B87A5A"),
      envMapIntensity: 0.5,
    });
    const nail = new THREE.MeshPhysicalMaterial({
      color: "#E3B192",
      roughness: 0.3,
      clearcoat: 0.75,
      clearcoatRoughness: 0.22,
      envMapIntensity: 0.6,
    });
    const board = new THREE.MeshStandardMaterial({
      color: "#17283A",
      roughness: 0.42,
      metalness: 0.35,
      envMapIntensity: 0.7,
    });
    return { leather, leatherPanel, skin, nail, board };
  }, []);
}

type Materials = ReturnType<typeof useMaterials>;

// ---------------------------------------------------------------------------
// Small geometry helpers.
// ---------------------------------------------------------------------------

/** A rounded box, cached by its dimensions. */
function useRoundedBox(w: number, h: number, d: number, r = 0.04) {
  return useMemo(() => new RoundedBoxGeometry(w, h, d, 4, r), [w, h, d, r]);
}

/**
 * One tapered finger segment lying along -Z, with a spherical cap at the
 * far end so joints read as knuckles rather than cut tubes.
 */
function Segment({
  length,
  rNear,
  rFar,
  material,
  cap = true,
}: {
  length: number;
  rNear: number;
  rFar: number;
  material: THREE.Material;
  cap?: boolean;
}) {
  return (
    <group>
      {/* openEnded when a cap sphere follows: the cylinder's own flat lid
          sits exactly on the sphere's equator and the two z-fight into a
          visible ring right across the fingertip. */}
      <mesh position={[0, 0, -length / 2]} rotation={[Math.PI / 2, 0, 0]} material={material}>
        <cylinderGeometry args={[rFar, rNear, length, 24, 1, cap]} />
      </mesh>
      {cap && (
        <mesh position={[0, 0, -length]} material={material}>
          <sphereGeometry args={[rFar, 24, 18]} />
        </mesh>
      )}
    </group>
  );
}

// ---------------------------------------------------------------------------
// A sensor node: an emissive bead whose glow tracks its channel's value.
// ---------------------------------------------------------------------------

function SensorNode({
  position,
  color,
  value,
  radius = 0.05,
  pulse = 0,
}: {
  position: [number, number, number];
  color: string;
  /** Normalised [0,1]; drives emissive intensity and halo size. */
  value: number;
  radius?: number;
  /** Extra 0-1 pulse term, used for the PPG bead's heartbeat. */
  pulse?: number;
}) {
  const halo = useRef<THREE.Mesh>(null);
  const core = useRef<THREE.Mesh>(null);

  useFrame(() => {
    const v = Math.max(0, Math.min(1, value));
    if (halo.current) {
      halo.current.scale.setScalar((1 + v * 0.8 + pulse * 0.45) * 1.85);
      (halo.current.material as THREE.MeshBasicMaterial).opacity = 0.08 + v * 0.26;
    }
    if (core.current) {
      (core.current.material as THREE.MeshStandardMaterial).emissiveIntensity =
        0.3 + v * 2.4 + pulse * 0.9;
      core.current.scale.setScalar(1 + pulse * 0.2);
    }
  });

  return (
    <group position={position}>
      <mesh ref={halo}>
        <sphereGeometry args={[radius, 16, 16]} />
        <meshBasicMaterial color={color} transparent opacity={0.16} depthWrite={false} />
      </mesh>
      <mesh ref={core}>
        <sphereGeometry args={[radius, 24, 20]} />
        <meshStandardMaterial color={color} emissive={color} emissiveIntensity={1} roughness={0.3} />
      </mesh>
    </group>
  );
}

// ---------------------------------------------------------------------------
// A surface-hugging trace from a sensor back to the wrist hub.
// ---------------------------------------------------------------------------

function SignalTrace({
  waypoints,
  color,
  active,
  speed = 0.55,
  offset = 0,
}: {
  /** Ordered points from sensor to hub. Routed over the back of the hand
   *  rather than arcing through the air, so a trace reads as a cable
   *  stitched to the glove — which is what it is. */
  waypoints: [number, number, number][];
  color: string;
  /** When false the trace is drawn but no packet travels — a sensor that
   *  is present and not reporting is a different thing from one absent. */
  active: boolean;
  speed?: number;
  offset?: number;
}) {
  const spark = useRef<THREE.Mesh>(null);

  const curve = useMemo(
    () => new THREE.CatmullRomCurve3(waypoints.map((p) => new THREE.Vector3(...p)), false, "catmullrom", 0.4),
    [waypoints]
  );
  const geometry = useMemo(() => new THREE.TubeGeometry(curve, 64, 0.0058, 6, false), [curve]);
  const material = useMemo(
    () =>
      new THREE.MeshStandardMaterial({
        color,
        emissive: new THREE.Color(color),
        emissiveIntensity: 0.55,
        roughness: 0.4,
      }),
    [color]
  );

  useFrame(({ clock }) => {
    if (!spark.current) return;
    spark.current.visible = active;
    if (!active) return;
    const t = (((clock.elapsedTime * speed + offset) % 1) + 1) % 1;
    const p = curve.getPoint(t);
    spark.current.position.set(p.x, p.y, p.z);
    // Fade in and out at the ends so packets enter and leave rather than
    // popping into existence mid-cable.
    (spark.current.material as THREE.MeshBasicMaterial).opacity = 0.2 + 0.8 * Math.sin(Math.PI * t);
  });

  return (
    <group>
      <mesh geometry={geometry} material={material} />
      <mesh ref={spark}>
        <sphereGeometry args={[0.019, 12, 12]} />
        <meshBasicMaterial color={color} transparent opacity={0.9} depthWrite={false} />
      </mesh>
    </group>
  );
}

// ---------------------------------------------------------------------------
// One finger: leather-gloved proximal phalanx, bare middle and distal.
// ---------------------------------------------------------------------------

interface FingerSpec {
  key: string;
  x: number;
  /** MCP knuckle depth — the knuckle line is an arc, not a straight edge. */
  z: number;
  /** Outward fan from the middle finger, radians. */
  splay: number;
  radius: number;
  lengths: [number, number, number];
}

function Finger({
  spec,
  curl,
  flexValue,
  materials,
  showTipSensor,
  dim,
  ppgPulse,
}: {
  spec: FingerSpec;
  /** 0-1 clench for this finger. */
  curl: number;
  flexValue: number;
  materials: Materials;
  showTipSensor: boolean;
  dim: boolean;
  ppgPulse: number;
}) {
  const mcp = useRef<THREE.Group>(null);
  const pip = useRef<THREE.Group>(null);
  const dip = useRef<THREE.Group>(null);

  const [pl, ml, dl] = spec.lengths;
  const r0 = spec.radius;
  const r1 = r0 * 0.92;
  const r2 = r0 * 0.84;
  const r3 = r0 * 0.78;

  useFrame(() => {
    // Distal joints curl further than proximal ones, which is what a hand
    // actually does and what makes a clench read as a clench. A relaxed
    // hand is not straight either, so curl rides on top of a resting bend.
    const c = Math.max(0, Math.min(1, curl));
    const ease = c * c * (3 - 2 * c);
    // NEGATIVE rotation.x closes the hand. Rotating a -Z-facing finger by
    // +x maps it to (0, sin a, -cos a) — i.e. it lifts the finger AWAY from
    // the palm. The first pass had the sign the other way and every finger
    // hyperextended backwards as clench rose, which from a top-down camera
    // just looked like the fingers were not moving at all.
    const set = (g: THREE.Group | null, rest: number, gain: number) => {
      if (g) g.rotation.x = THREE.MathUtils.lerp(g.rotation.x, -(rest + ease * gain), 0.14);
    };
    // Gains are deliberately well short of a real fist. At full anatomical
    // curl the fingers fold under the palm and vanish from a dorsal view,
    // taking the flex strips and the fingertip sensor with them — the
    // things this model exists to show. The mapping is monotonic and
    // legible rather than calibrated, and it is not presented as a joint
    // angle anywhere.
    set(mcp.current, 0.0, 0.13);
    set(pip.current, 0.02, 0.24);
    set(dip.current, 0.02, 0.19);
  });

  return (
    <group position={[spec.x, 0.02, spec.z]} rotation={[0, spec.splay, 0]}>
      <group ref={mcp}>
        {/* Proximal phalanx — inside the glove. */}
        <Segment length={pl} rNear={r0} rFar={r1} material={materials.leather} cap={false} />

        {/* Flex sensor strip, dorsal surface, over the proximal phalanx. */}
        <mesh position={[0, r1 * 0.92, -pl / 2]} rotation={[Math.PI / 2, 0, 0]}>
          <cylinderGeometry args={[0.016, 0.016, pl * 0.86, 8]} />
          <meshStandardMaterial
            color={SIG.clench}
            emissive={SIG.clench}
            emissiveIntensity={dim ? 0.05 : 0.2 + flexValue * 1.7}
            roughness={0.45}
          />
        </mesh>

        {/* Rolled cuff where the glove ends, just past the first knuckle. */}
        <mesh position={[0, 0, -pl]} rotation={[Math.PI / 2, 0, 0]} material={materials.leatherPanel}>
          <cylinderGeometry args={[r1 * 1.13, r1 * 1.13, 0.055, 20]} />
        </mesh>

        <group ref={pip} position={[0, 0, -pl]}>
          {/* Middle phalanx — bare skin. */}
          <Segment length={ml} rNear={r1} rFar={r2} material={materials.skin} cap={false} />
          {/* Knuckle bulge at the joint. */}
          <mesh position={[0, 0, -ml]} material={materials.skin}>
            <sphereGeometry args={[r2 * 1.02, 18, 14]} />
          </mesh>

          <group ref={dip} position={[0, 0, -ml]}>
            {/* Distal phalanx and fingertip. */}
            <Segment length={dl} rNear={r2} rFar={r3} material={materials.skin} />
            {/* Nail: a flattened ellipsoid set into the dorsal surface. */}
            <mesh
              position={[0, r3 * 0.78, -dl * 0.55]}
              rotation={[-0.2, 0, 0]}
              scale={[r3 * 0.7, r3 * 0.26, dl * 0.42]}
              material={materials.nail}
            >
              <sphereGeometry args={[1, 20, 16]} />
            </mesh>

            {showTipSensor && (
              <>
                {/* MAX30102 clipped to the fingertip, per docs/BOM.md. */}
                <mesh position={[0, 0, -dl * 0.72]} rotation={[Math.PI / 2, 0, 0]} material={materials.board}>
                  <cylinderGeometry args={[r3 * 1.08, r3 * 1.08, 0.045, 20]} />
                </mesh>
                {/* The bead sits on the PAD of the finger, which is where a
                    PPG sensor actually reads from. */}
                <SensorNode
                  position={[0, -r3 * 0.82, -dl * 0.72]}
                  color={SIG.hrv}
                  value={dim ? 0 : 1}
                  radius={0.026}
                  pulse={ppgPulse}
                />
              </>
            )}
          </group>
        </group>
      </group>
    </group>
  );
}

// ---------------------------------------------------------------------------
// The glove assembly.
// ---------------------------------------------------------------------------

// Knuckle line is an arc: the middle finger sits furthest forward.
const FINGERS: FingerSpec[] = [
  // The glove ends just past the first knuckle, so the gloved phalanx is
  // the SHORT part and roughly two thirds of each finger is bare — as in
  // the reference. An earlier split had the leather section dominating,
  // which made the fingers read as stubs poking out of long black tubes.
  { key: "index", x: 0.215, z: -0.34, splay: -0.09, radius: 0.081, lengths: [0.235, 0.265, 0.225] },
  { key: "middle", x: 0.072, z: -0.38, splay: -0.03, radius: 0.085, lengths: [0.25, 0.29, 0.245] },
  { key: "ring", x: -0.072, z: -0.36, splay: 0.05, radius: 0.080, lengths: [0.235, 0.265, 0.22] },
  { key: "little", x: -0.208, z: -0.30, splay: 0.14, radius: 0.068, lengths: [0.19, 0.215, 0.185] },
];

/** The Nano at the wrist. Every trace runs back here, as on the real glove. */
// Seated on the cuff surface (cuff lid is at y = 0.096), not floating
// above it — a 0.03 gap is small in units and glaring on screen.
const HUB: [number, number, number] = [0.02, 0.113, 0.38];
const IMU_NODE: [number, number, number] = [-0.075, 0.098, 0.26];

function GloveAssembly({
  frame,
  connected,
  materials,
}: {
  frame: SignalFrame | null;
  connected: boolean;
  materials: Materials;
}) {
  const root = useRef<THREE.Group>(null);
  const jitterSeed = useRef(Math.random() * 100);

  const clench = frame?.clench ?? 0;
  const fidget = frame?.fidget ?? 0;
  const hrv = frame?.hrv ?? 0;
  const bpm = frame?.bpm ?? 0;

  // Per-finger values only exist in demo mode — see the component
  // docstring. In live mode every finger shows the same aggregate.
  const perFinger =
    frame?.perSensorAvailable && frame.flexPerSensor
      ? frame.flexPerSensor
      : [clench, clench, clench, clench];

  const [ppgPulse, setPpgPulse] = useState(0);

  // A hand back is wider than it is deep and barely thicker than a finger.
  // The first pass had it long, thick and square, which read as a slab with
  // fingers glued to one edge rather than as a hand.
  // Built tall with a large corner radius and then squashed on Y, rather
  // than built flat. A RoundedBox at its final height leaves a wide flat
  // lid (0.46 x 0.52 here) that catches the key light as a hard bright
  // rectangle and reads as a plate. Rounding first and scaling after gives
  // a genuinely domed back with no second overlapping mesh to z-fight.
  const palmGeo = useRoundedBox(0.62, 0.34, 0.68, 0.15);
  const cuffGeo = useRoundedBox(0.46, 0.34, 0.24, 0.115);
  const hubGeo = useRoundedBox(0.2, 0.042, 0.12, 0.015);

  useFrame(({ clock }) => {
    if (!root.current) return;
    const t = clock.elapsedTime;

    // No idle auto-rotation. It fought the orbit rig — which moves the
    // camera, not the model — so the two compounded and the hand drifted to
    // an arbitrary angle within seconds of load. A steady default view the
    // viewer can drag beats motion for its own sake.

    // Fidget: the MPU6050 measures wrist motion, so wrist motion is what
    // it drives. Amplitude is deliberately small — a hand vibrating across
    // the screen would misrepresent a 0.2 fidget score as chaos.
    const amp = fidget * 0.04;
    const s = jitterSeed.current;
    root.current.position.x = Math.sin(t * 11.3 + s) * amp;
    root.current.position.y = Math.sin(t * 13.7 + s * 1.7) * amp * 0.7;
    root.current.rotation.z = Math.sin(t * 9.1 + s * 2.3) * amp * 1.3;

    // PPG heartbeat at the real reported BPM, so a viewer watching the
    // fingertip is watching the actual reported rate, not a stock loop.
    if (bpm > 0) {
      const phase = (t * (bpm / 60)) % 1;
      // Sharp systolic upstroke, slower decay — a PPG-shaped envelope.
      const env = phase < 0.15 ? phase / 0.15 : Math.max(0, 1 - (phase - 0.15) / 0.5);
      setPpgPulse(env * env);
    } else if (ppgPulse !== 0) {
      setPpgPulse(0);
    }
  });

  const dim = !connected || !frame;

  // Traces run knuckle -> across the back of the hand -> hub, converging at
  // the wrist the way the real harness does.
  //
  // They deliberately STOP at the knuckle rather than continuing up the
  // finger. These waypoints are fixed in the hand's frame, but the fingers
  // rotate as clench rises — so a trace drawn to a fingertip stayed put
  // while the finger curled out from under it, leaving a cable hanging in
  // mid-air. Anything that has to move with a finger (the flex strip, the
  // fingertip PPG bead) is parented INSIDE the finger group instead, so it
  // rotates with the joint it is attached to.
  const fingerTrace = (f: FingerSpec): [number, number, number][] => [
    [f.x, f.radius * 0.9, f.z - 0.02],
    [f.x * 0.86, 0.085, f.z + 0.14],
    [f.x * 0.42, 0.098, 0.14],
    HUB,
  ];

  return (
    <group ref={root} position={[0, -0.05, 0]}>
      {/* ---- Glove shell over the back of the hand ----
          Built as overlapping soft masses rather than a box with panels
          stuck on it. The first pass used a raised rectangular panel with
          welt seams around it, which at render scale read as a picture
          frame drawn on a slab — the hard rectangle edge was the single
          most artificial thing in the model. */}
      <mesh geometry={palmGeo} material={materials.leather} position={[0, 0, -0.04]} scale={[1, 0.52, 1]} />
      {/* Knuckle mound, sitting clearly proud of the palm. Kept as the
          only added mass on the back of the hand: an earlier pass stacked a
          dorsal dome and a raised panel on here too, and every one of those
          near-parallel overlapping faces produced either z-fighting or a
          broad specular blob that read as a translucent grey rectangle
          floating over the glove. One soft mass, no coincident lids. */}
      <mesh position={[0, 0.026, -0.29]} scale={[0.285, 0.075, 0.15]} material={materials.leather}>
        <sphereGeometry args={[1, 26, 18]} />
      </mesh>

      {/* Thenar mass at the base of the thumb — a hand is not a slab. */}
      <mesh position={[0.27, -0.01, 0.07]} rotation={[0, -0.2, 0]} scale={[0.12, 0.085, 0.21]} material={materials.leather}>
        <sphereGeometry args={[1, 22, 16]} />
      </mesh>

      {/* ---- Wrist cuff ----
          Overlapped into the palm and capsule-ended. Previously this was a
          box plus a cylinder whose flat lid faced the camera, so the wrist
          appeared to be a detached tube with a hole in it. */}
      <mesh geometry={cuffGeo} material={materials.leather} position={[0, -0.004, 0.32]} scale={[1, 0.58, 1]} />
      <mesh position={[0, -0.004, 0.42]} rotation={[0, 0, Math.PI / 2]} material={materials.leatherPanel}>
        <capsuleGeometry args={[0.1, 0.34, 8, 24]} />
      </mesh>

      {/* ---- Fingers ---- */}
      {FINGERS.map((f, i) => (
        <Finger
          key={f.key}
          spec={f}
          curl={perFinger[i] ?? clench}
          flexValue={perFinger[i] ?? clench}
          materials={materials}
          showTipSensor={f.key === "index"}
          dim={dim}
          ppgPulse={dim ? 0 : ppgPulse}
        />
      ))}

      {/* ---- Thumb: gloved base, bare tip ---- */}
      {/* Swung out to the side and forward, and dropped below the plane of
          the hand. A thumb lying flat in the palm plane — which is what this
          had in its first pass — reads as a fifth finger stuck on sideways. */}
      <group position={[0.265, -0.03, 0.02]} rotation={[0.2, -0.62, 0]}>
        <Segment length={0.22} rNear={0.086} rFar={0.078} material={materials.leather} cap={false} />
        <mesh position={[0, 0, -0.22]} rotation={[Math.PI / 2, 0, 0]} material={materials.leatherPanel}>
          <cylinderGeometry args={[0.089, 0.089, 0.045, 20]} />
        </mesh>
        <group position={[0, 0, -0.22]} rotation={[0.1, -0.16, 0]}>
          <Segment length={0.2} rNear={0.078} rFar={0.066} material={materials.skin} />
          <mesh
            position={[0, 0.05, -0.125]}
            rotation={[-0.3, 0, 0]}
            scale={[0.05, 0.017, 0.078]}
            material={materials.nail}
          >
            <sphereGeometry args={[1, 18, 14]} />
          </mesh>
        </group>
      </group>

      {/* ---- Electronics ---- */}
      {/* Arduino Nano at the wrist — the hub every trace runs back to. */}
      <mesh geometry={hubGeo} material={materials.board} position={HUB} />
      {/* USB cable leaving the hub. */}
      <mesh position={[0, 0.095, 0.48]} rotation={[Math.PI / 2, 0, 0]}>
        <cylinderGeometry args={[0.021, 0.021, 0.2, 12]} />
        <meshStandardMaterial color="#1A1C22" roughness={0.85} />
      </mesh>

      {/* MPU6050 in the wrist pocket. */}
      <mesh position={IMU_NODE} material={materials.board}>
        <boxGeometry args={[0.1, 0.03, 0.085]} />
      </mesh>
      <SensorNode position={IMU_NODE} color={SIG.fidget} value={dim ? 0 : fidget} radius={0.034} />

      {/* HRV readout node, on the hub end of the PPG trace. */}
      <SensorNode position={[0.1, 0.14, 0.35]} color={SIG.hrv} value={dim ? 0 : hrv} radius={0.021} />

      {/* ---- Traces ---- */}
      {/* PPG trace. Starts at the base of the index finger, not the
          fingertip: the fingertip moves with the curl and a fixed trace
          drawn to it detaches. The bead at the fingertip is parented to
          the distal segment, so the sensor itself still travels. */}
      <SignalTrace
        waypoints={[
          [FINGERS[0].x, FINGERS[0].radius * 0.9, FINGERS[0].z - 0.02],
          [FINGERS[0].x * 0.95, 0.09, FINGERS[0].z + 0.2],
          [0.11, 0.1, 0.16],
          HUB,
        ]}
        color={SIG.hrv}
        active={!dim}
        speed={0.42}
      />
      <SignalTrace
        waypoints={[IMU_NODE, [-0.02, 0.104, 0.32], HUB]}
        color={SIG.fidget}
        active={!dim}
        speed={0.8}
        offset={0.4}
      />
      {FINGERS.map((f, i) => (
        <SignalTrace
          key={`trace-${f.key}`}
          waypoints={fingerTrace(f)}
          color={SIG.clench}
          active={!dim}
          speed={0.55}
          offset={i * 0.22}
        />
      ))}
    </group>
  );
}

// ---------------------------------------------------------------------------
// Image-based lighting. Black leather is almost entirely reflection — with
// direct lights alone it reads as flat charcoal plastic, so the shell needs
// something to reflect. RoomEnvironment is a built-in three.js scene, so
// this costs no asset download.
// ---------------------------------------------------------------------------

function StudioEnvironment() {
  const { gl, scene } = useThree();
  useEffect(() => {
    let generated: THREE.Texture | null = null;
    try {
      const pmrem = new THREE.PMREMGenerator(gl);
      generated = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
      scene.environment = generated;
      pmrem.dispose();
    } catch (err) {
      // Losing IBL costs some material richness and nothing else, so it
      // must not take the whole view down with it.
      console.warn("GloveModel3D: environment map unavailable, falling back to direct lights", err);
    }
    return () => {
      scene.environment = null;
      generated?.dispose();
    };
  }, [gl, scene]);
  return null;
}

// ---------------------------------------------------------------------------
// Drag-to-orbit. Hand-rolled rather than pulling in a control library for
// two gestures — it keeps the dependency surface (and the bundle) small.
// ---------------------------------------------------------------------------

function OrbitRig({ children }: { children: React.ReactNode }) {
  const { gl, camera } = useThree();
  const drag = useRef({ active: false, x: 0, y: 0 });
  // A three-quarter view from ABOVE. The pitch matters more than it looks:
  // the camera orbits on sin(-pitch) for height, so a shallow pitch puts it
  // level with the wrist, the palm occludes the fingers, and the hand reads
  // back-to-front. It needs to be high enough that the back of the glove —
  // where every sensor is — faces the viewer and the fingers run up-screen.
  const target = useRef({ yaw: 0.44, pitch: -0.72 });
  const zoom = useRef(3.75);

  useEffect(() => {
    const el = gl.domElement;
    const down = (e: PointerEvent) => {
      drag.current = { active: true, x: e.clientX, y: e.clientY };
      el.setPointerCapture(e.pointerId);
    };
    const move = (e: PointerEvent) => {
      if (!drag.current.active) return;
      target.current.yaw += (e.clientX - drag.current.x) * 0.008;
      target.current.pitch = Math.max(
        -1.25,
        Math.min(0.9, target.current.pitch + (e.clientY - drag.current.y) * 0.006)
      );
      drag.current.x = e.clientX;
      drag.current.y = e.clientY;
    };
    const up = (e: PointerEvent) => {
      drag.current.active = false;
      try {
        el.releasePointerCapture(e.pointerId);
      } catch {
        /* pointer already released */
      }
    };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      zoom.current = Math.max(2.2, Math.min(6.5, zoom.current + e.deltaY * 0.0022));
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    el.addEventListener("wheel", wheel, { passive: false });
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
      el.removeEventListener("wheel", wheel);
    };
  }, [gl]);

  useFrame(() => {
    const { yaw, pitch } = target.current;
    const r = zoom.current;
    camera.position.set(
      Math.sin(yaw) * Math.cos(pitch) * r,
      Math.sin(-pitch) * r,
      Math.cos(yaw) * Math.cos(pitch) * r
    );
    // The hand spans roughly z -0.75 (fingertips) to +0.6 (cuff), so its
    // centre is forward of the origin. Aiming there keeps it framed instead
    // of pushed to a corner.
    camera.lookAt(0, -0.02, -0.08);
  });

  return <>{children}</>;
}

// ---------------------------------------------------------------------------

function Scene({ frame, connected }: { frame: SignalFrame | null; connected: boolean }) {
  const materials = useMaterials();
  return (
    <>
      <StudioEnvironment />
      {/* Light-theme studio rig: soft key from above-left, cool fill from
          the right, and a rim behind so the black shell keeps an edge
          against a pale page instead of dissolving into it. */}
      <ambientLight intensity={0.62} />
      <directionalLight position={[2.5, 4.5, 2]} intensity={1.35} />
      <directionalLight position={[-3, 1.4, 0.5]} intensity={0.5} color="#B6CFEE" />
      {/* Rim from behind and above: without it the black shell has no edge
          against a pale page and the silhouette dissolves. */}
      <directionalLight position={[-0.5, 2.2, -3.5]} intensity={1.1} color="#FFF1DE" />
      <OrbitRig>
        <GloveAssembly frame={frame} connected={connected} materials={materials} />
      </OrbitRig>
    </>
  );
}

export default function GloveModel3D({ frame, connected, className = "" }: GloveModel3DProps) {
  return (
    <div className={`relative ${className}`}>
      <Canvas
        dpr={[1, 2]}
        camera={{ fov: 30, position: [1.5, 2.1, 2.6] }}
        gl={{ antialias: true, alpha: true }}
        // r3f mounts nothing until it has measured a non-zero container.
        // Measuring immediately rather than on a debounce avoids a blank
        // frame when this panel is revealed at size — which is exactly
        // how it appears here, inside a lazily-loaded Suspense boundary.
        resize={{ debounce: 0, scroll: false }}
      >
        <Scene frame={frame} connected={connected} />
      </Canvas>

      <p className="pointer-events-none absolute bottom-2 left-0 right-0 text-center text-2xs text-ink-3">
        drag to rotate · scroll to zoom
      </p>
    </div>
  );
}
