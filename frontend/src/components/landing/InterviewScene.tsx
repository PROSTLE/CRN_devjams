import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";

import { CHANNEL_COLORS, SUPPRESSION_DIVERGING } from "../../lib/signals";

/**
 * components/landing/InterviewScene.tsx — the pinned scroll scene.
 *
 * THE SEQUENCE
 * ------------
 * A clinical interview, then progressively inward:
 *
 *   1  the room — two people, a table, a microphone
 *   2  the face — composed, and a bead of sweat running down it
 *   3  inside — the chest goes translucent and the heart is beating fast
 *   4  the hand — under the table, out of the interviewer's sight, gripping
 *   5  the gap — the two channels resolve into one signal
 *   6  the handoff to the solution copy
 *
 * The whole scene is a pure function of one number, `progress` 0→1, driven by
 * how far the pinned section has scrolled. Beat boundaries live in one table
 * (`BEATS` in pages/Landing.tsx) so the copy, the aria text and the camera
 * cannot drift apart.
 *
 * WHY THE PEOPLE LOOK LIKE THIS
 * -----------------------------
 * Stylised and cartoon-proportioned, never photoreal. Two independent
 * reasons, and both are load-bearing: there is no real person whose likeness
 * could be used here without inventing one, and CRN never persists raw video
 * — a landing page implying a camera is watching someone's actual face would
 * misrepresent the privacy model the product is built on. A clearly-drawn
 * character reads as an illustration of the situation, which is what it is.
 *
 * WHY THE PAYOFF IS THE REAL FORMULA
 * ----------------------------------
 * At beat 5 the sweat/heart line and the hand line converge into one point.
 * That is not an "AI magic" flourish: it is
 * `suppression_index = composite_glove_tension − tension_pose`
 * (backend/ml/tension_utils.py, Section 8) drawn literally — two channels
 * subtracting into one signal, in the same diverging colours the app uses for
 * that value everywhere else. The page and the product say the same thing.
 */

export interface InterviewSceneProps {
  /** 0 → 1 across the pinned section. */
  progress: number;
  /** When true the scene renders a still frame and nothing animates. */
  reducedMotion?: boolean;
}

/** Smoothstep ramp between two progress marks. */
function ramp(p: number, from: number, to: number): number {
  if (to === from) return p >= to ? 1 : 0;
  const t = Math.max(0, Math.min(1, (p - from) / (to - from)));
  return t * t * (3 - 2 * t);
}

// ---------------------------------------------------------------------------
// Palette. Warm, light-room values so the scene sits on a pale page instead
// of punching a dark rectangle through it.
// ---------------------------------------------------------------------------

const C = {
  skin: "#E3B08C",
  skinShadow: "#C98F६9".replace("६", "6"),
  hair: "#4A3526",
  suitGrey: "#8C929B",
  suitNavy: "#2E3950",
  shirt: "#F2F1EC",
  table: "#C79A6A",
  tableEdge: "#B08655",
  floor: "#EFEDE6",
  wall: "#E9E6DF",
  chair: "#D7D4CC",
  mic: "#2A2C31",
  glove: "#101116",
  heart: "#B0303A",
  heartDeep: "#7E1F28",
  vessel: "#C4454E",
  sweat: "#BFE3F2",
};

// ---------------------------------------------------------------------------
// Head — the one piece that has to carry expression.
// ---------------------------------------------------------------------------

function Head({
  bearded = false,
  ponytail = false,
  facingAway = false,
  sweat = 0,
  reducedMotion,
}: {
  bearded?: boolean;
  ponytail?: boolean;
  facingAway?: boolean;
  /** 0-1: how visible the sweat beads are. */
  sweat?: number;
  reducedMotion: boolean;
}) {
  const dropA = useRef<THREE.Mesh>(null);
  const dropB = useRef<THREE.Mesh>(null);
  const browRef = useRef<THREE.Group>(null);

  useFrame(({ clock }) => {
    if (reducedMotion) return;
    const t = clock.elapsedTime;

    // Two beads on staggered loops, running temple → jaw. They only exist
    // while `sweat` is up, and they fade out at the bottom of the run rather
    // than snapping back to the top.
    const run = (mesh: THREE.Mesh | null, phase: number, xOff: number) => {
      if (!mesh) return;
      if (sweat < 0.02) {
        mesh.visible = false;
        return;
      }
      mesh.visible = true;
      const k = ((t * 0.42 + phase) % 1 + 1) % 1;
      // Slight inward curve as it crosses the cheek.
      mesh.position.set(xOff - k * 0.012, 0.1 - k * 0.235, 0.108 - k * 0.02);
      mesh.scale.set(1, 1 + k * 0.5, 1);
      const fade = Math.min(1, k * 6) * (1 - Math.max(0, (k - 0.82) / 0.18));
      (mesh.material as THREE.MeshPhysicalMaterial).opacity = fade * sweat * 0.92;
    };
    run(dropA.current, 0, 0.118);
    run(dropB.current, 0.55, 0.104);

    // A small brow tightening as the sweat comes up. Expression, not a
    // measurement — the copy never claims this is what the model reads.
    if (browRef.current) browRef.current.position.y = -sweat * 0.012;
  });

  return (
    <group>
      {/* Skull — slightly tall, softened at the jaw. */}
      <mesh castShadow>
        <sphereGeometry args={[0.155, 40, 32]} />
        <meshStandardMaterial color={C.skin} roughness={0.72} />
      </mesh>
      <mesh position={[0, -0.075, 0.012]} scale={[0.85, 0.72, 0.9]} castShadow>
        <sphereGeometry args={[0.155, 32, 24]} />
        <meshStandardMaterial color={C.skin} roughness={0.72} />
      </mesh>
      {/* Ears */}
      {[-1, 1].map((s) => (
        <mesh key={s} position={[s * 0.152, -0.005, 0]} scale={[0.35, 0.62, 0.5]}>
          <sphereGeometry args={[0.06, 16, 12]} />
          <meshStandardMaterial color={C.skin} roughness={0.75} />
        </mesh>
      ))}

      {/* Hair: a crown cap swept back off the forehead. An earlier pass used
          a deeper hemisphere, which came down over the brows and read as a
          bowl cut swallowing the face. */}
      <mesh position={[0, 0.012, -0.016]} rotation={[-0.16, 0, 0]} scale={[1.045, 1.02, 1.06]}>
        <sphereGeometry args={[0.156, 36, 28, 0, Math.PI * 2, 0, Math.PI * 0.44]} />
        <meshStandardMaterial color={C.hair} roughness={0.85} />
      </mesh>
      {/* Sideburns, tying the hair into the beard. */}
      {bearded &&
        [-1, 1].map((s) => (
          <mesh key={`sb${s}`} position={[s * 0.132, -0.02, 0.028]} scale={[0.3, 0.75, 0.55]}>
            <sphereGeometry args={[0.075, 14, 12]} />
            <meshStandardMaterial color={C.hair} roughness={0.9} />
          </mesh>
        ))}

      {ponytail && (
        <>
          <mesh position={[0, -0.02, -0.14]} scale={[0.55, 0.5, 0.5]}>
            <sphereGeometry args={[0.13, 20, 16]} />
            <meshStandardMaterial color={C.hair} roughness={0.85} />
          </mesh>
          <mesh position={[0, -0.2, -0.17]} rotation={[0.25, 0, 0]}>
            <capsuleGeometry args={[0.045, 0.24, 6, 16]} />
            <meshStandardMaterial color={C.hair} roughness={0.85} />
          </mesh>
        </>
      )}

      {/* Face features are omitted entirely on a head turned away — drawing
          eyes on the back of a skull is the sort of detail that makes a
          scene read as careless. */}
      {!facingAway && (
        <>
          {/* Eyes */}
          {[-1, 1].map((s) => (
            <group key={s} position={[s * 0.058, 0.018, 0.132]}>
              <mesh scale={[1, 0.86, 0.5]}>
                <sphereGeometry args={[0.026, 20, 16]} />
                <meshStandardMaterial color="#FBFAF7" roughness={0.35} />
              </mesh>
              <mesh position={[0, 0, 0.012]}>
                <sphereGeometry args={[0.0125, 16, 12]} />
                <meshStandardMaterial color="#2B2016" roughness={0.25} />
              </mesh>
            </group>
          ))}
          {/* Brows */}
          <group ref={browRef}>
            {[-1, 1].map((s) => (
              <mesh
                key={s}
                position={[s * 0.057, 0.055, 0.134]}
                rotation={[0, 0, s * -0.16]}
                scale={[1, 0.34, 0.45]}
              >
                <capsuleGeometry args={[0.013, 0.052, 4, 10]} />
                <meshStandardMaterial color={C.hair} roughness={0.9} />
              </mesh>
            ))}
          </group>
          {/* Nose */}
          <mesh position={[0, -0.008, 0.15]} scale={[0.72, 1, 0.85]}>
            <sphereGeometry args={[0.026, 16, 12]} />
            <meshStandardMaterial color={C.skin} roughness={0.7} />
          </mesh>

          {bearded && (
            <>
              {/* Beard as a solid lower-face mass. The previous version used a
                  phi-sliced sphere shell, which rendered as a dark band across
                  the chin — a chinstrap, not a beard. */}
              <mesh position={[0, -0.118, 0.012]} scale={[1.0, 0.72, 1.0]}>
                <sphereGeometry args={[0.148, 32, 26]} />
                <meshStandardMaterial color={C.hair} roughness={0.92} />
              </mesh>
              {/* Moustache, tucked directly under the nose. */}
              <mesh position={[0, -0.042, 0.132]} rotation={[0.1, 0, 0]} scale={[1, 0.38, 0.5]}>
                <capsuleGeometry args={[0.021, 0.05, 4, 12]} />
                <meshStandardMaterial color={C.hair} roughness={0.92} />
              </mesh>
              {/* Mouth: a slit on the beard, so the lower face is not a
                  featureless dark mass at close range. */}
              <mesh position={[0, -0.072, 0.127]} rotation={[0, 0, Math.PI / 2]} scale={[1, 1, 0.4]}>
                <capsuleGeometry args={[0.006, 0.042, 4, 8]} />
                <meshStandardMaterial color="#4A2A24" roughness={0.8} />
              </mesh>
            </>
          )}

          {/* Sweat beads. Physical material with transmission so they read as
              water rather than as white dots. */}
          {[dropA, dropB].map((r, i) => (
            <mesh key={i} ref={r} visible={false} scale={[1, 1.25, 1]}>
              <sphereGeometry args={[0.0105, 14, 12]} />
              <meshPhysicalMaterial
                color={C.sweat}
                roughness={0.06}
                transmission={0.85}
                thickness={0.02}
                transparent
                opacity={0}
                ior={1.33}
              />
            </mesh>
          ))}
        </>
      )}
    </group>
  );
}

// ---------------------------------------------------------------------------
// The heart. Stylised but anatomically arranged: two ventricle masses, an
// aortic arch, a pulmonary trunk and vena cava.
// ---------------------------------------------------------------------------

function Heart({ visible, bpm, reducedMotion }: { visible: number; bpm: number; reducedMotion: boolean }) {
  const group = useRef<THREE.Group>(null);
  const glow = useRef<THREE.Mesh>(null);

  const arch = useMemo(() => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0.01, 0.1, 0),
      new THREE.Vector3(0.015, 0.2, -0.01),
      new THREE.Vector3(-0.045, 0.25, -0.02),
      new THREE.Vector3(-0.085, 0.17, -0.03),
      new THREE.Vector3(-0.08, 0.05, -0.04),
    ]);
    return new THREE.TubeGeometry(curve, 40, 0.028, 14, false);
  }, []);

  const pulmonary = useMemo(() => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-0.03, 0.08, 0.03),
      new THREE.Vector3(-0.02, 0.19, 0.02),
      new THREE.Vector3(0.04, 0.24, -0.01),
      new THREE.Vector3(0.085, 0.19, -0.02),
    ]);
    return new THREE.TubeGeometry(curve, 32, 0.023, 12, false);
  }, []);

  useFrame(({ clock }) => {
    if (!group.current) return;
    group.current.visible = visible > 0.01;
    if (visible <= 0.01) return;

    if (reducedMotion) {
      group.current.scale.setScalar(visible);
      return;
    }
    const t = clock.elapsedTime;
    // A real double-thump: a sharp systolic contraction, a smaller second
    // beat, then a long relaxation. A single sine wave reads as a pulsing
    // blob rather than a heart.
    const rate = Math.max(40, bpm) / 60;
    const phase = (t * rate) % 1;
    const beat =
      phase < 0.1
        ? Math.sin((phase / 0.1) * Math.PI)
        : phase < 0.26
        ? 0.45 * Math.sin(((phase - 0.14) / 0.12) * Math.PI)
        : 0;
    const s = visible * (1 + Math.max(0, beat) * 0.085);
    group.current.scale.set(s * 1.02, s * (1 - Math.max(0, beat) * 0.03), s);
    if (glow.current) {
      (glow.current.material as THREE.MeshBasicMaterial).opacity =
        (0.05 + Math.max(0, beat) * 0.16) * visible;
      glow.current.scale.setScalar(1 + Math.max(0, beat) * 0.12);
    }
  });

  return (
    <group ref={group} visible={false}>
      {/* Left ventricle — the big conical mass, apex down and forward. */}
      <mesh rotation={[0.18, 0, 0.2]} scale={[0.9, 1.12, 0.88]}>
        <sphereGeometry args={[0.105, 40, 32]} />
        <meshStandardMaterial color={C.heart} roughness={0.42} />
      </mesh>
      <mesh position={[0.012, -0.105, 0.012]} rotation={[0.2, 0, 0.26]} scale={[0.62, 0.82, 0.6]}>
        <coneGeometry args={[0.098, 0.15, 28]} />
        <meshStandardMaterial color={C.heart} roughness={0.42} />
      </mesh>
      {/* Right ventricle — the smaller forward bulge. */}
      <mesh position={[-0.052, -0.008, 0.045]} scale={[0.78, 0.92, 0.72]}>
        <sphereGeometry args={[0.088, 32, 26]} />
        <meshStandardMaterial color={C.heartDeep} roughness={0.46} />
      </mesh>
      {/* Atria */}
      <mesh position={[0.055, 0.075, -0.018]} scale={[0.62, 0.55, 0.6]}>
        <sphereGeometry args={[0.075, 24, 20]} />
        <meshStandardMaterial color={C.heartDeep} roughness={0.5} />
      </mesh>

      {/* Great vessels */}
      <mesh geometry={arch}>
        <meshStandardMaterial color={C.vessel} roughness={0.45} />
      </mesh>
      <mesh geometry={pulmonary}>
        <meshStandardMaterial color={C.heartDeep} roughness={0.5} />
      </mesh>
      {/* Vena cava stub */}
      <mesh position={[0.075, 0.12, -0.03]} rotation={[0, 0, -0.25]}>
        <capsuleGeometry args={[0.021, 0.1, 6, 12]} />
        <meshStandardMaterial color={C.vessel} roughness={0.5} />
      </mesh>

      {/* Coronary vessels — thin surface detail that stops it reading as a
          smooth blob at close range. */}
      {[
        { p: [0.02, 0.02, 0.1], r: [0.3, 0.2, 0.5], l: 0.13 },
        { p: [-0.06, -0.02, 0.075], r: [0.1, -0.3, 0.9], l: 0.1 },
      ].map((v, i) => (
        <mesh
          key={i}
          position={v.p as [number, number, number]}
          rotation={v.r as [number, number, number]}
        >
          <capsuleGeometry args={[0.006, v.l, 4, 8]} />
          <meshStandardMaterial color={C.heartDeep} roughness={0.55} />
        </mesh>
      ))}

      {/* Beat glow, tied to the same envelope. */}
      <mesh ref={glow}>
        <sphereGeometry args={[0.2, 20, 16]} />
        <meshBasicMaterial color={CHANNEL_COLORS.hrv} transparent opacity={0} depthWrite={false} />
      </mesh>
    </group>
  );
}

// ---------------------------------------------------------------------------
// A seated figure.
// ---------------------------------------------------------------------------

function Figure({
  suit,
  bearded = false,
  ponytail = false,
  facingAway = false,
  sweat = 0,
  chestOpacity = 1,
  reducedMotion,
  children,
}: {
  suit: string;
  bearded?: boolean;
  ponytail?: boolean;
  facingAway?: boolean;
  sweat?: number;
  /** Drops below 1 when the camera goes inside the chest. */
  chestOpacity?: number;
  reducedMotion: boolean;
  children?: React.ReactNode;
}) {
  const torso = useRef<THREE.Group>(null);
  const torsoMat = useRef<THREE.MeshStandardMaterial>(null);
  const shirtMat = useRef<THREE.MeshStandardMaterial>(null);

  useFrame(({ clock }) => {
    const o = Math.max(0, Math.min(1, chestOpacity));
    [torsoMat.current, shirtMat.current].forEach((m) => {
      if (!m) return;
      m.opacity = o;
      m.transparent = o < 0.999;
      m.depthWrite = o > 0.6;
    });
    if (reducedMotion || !torso.current) return;
    // Shallow, quick breathing. Subtle enough to read as alive rather than
    // as an animation playing.
    const b = Math.sin(clock.elapsedTime * 1.45) * 0.006;
    torso.current.scale.set(1 + b, 1 - b * 0.5, 1 + b);
  });

  return (
    <group>
      {/* Head sits on a short neck. */}
      <group position={[0, 1.42, 0]}>
        <Head
          bearded={bearded}
          ponytail={ponytail}
          facingAway={facingAway}
          sweat={sweat}
          reducedMotion={reducedMotion}
        />
      </group>
      <mesh position={[0, 1.28, 0]} castShadow>
        <cylinderGeometry args={[0.052, 0.062, 0.1, 20]} />
        <meshStandardMaterial color={C.skin} roughness={0.72} />
      </mesh>

      <group ref={torso}>
        {/* Shirt front */}
        <mesh position={[0, 1.06, 0.052]} castShadow>
          <cylinderGeometry args={[0.13, 0.15, 0.4, 24]} />
          <meshStandardMaterial ref={shirtMat} color={C.shirt} roughness={0.8} />
        </mesh>
        {/* Jacket */}
        <mesh position={[0, 1.03, 0]} castShadow>
          <cylinderGeometry args={[0.2, 0.235, 0.52, 28]} />
          <meshStandardMaterial ref={torsoMat} color={suit} roughness={0.86} />
        </mesh>
        {/* Shoulders */}
        {[-1, 1].map((s) => (
          <mesh key={s} position={[s * 0.185, 1.2, 0]} scale={[0.9, 0.72, 0.9]} castShadow>
            <sphereGeometry args={[0.088, 20, 16]} />
            <meshStandardMaterial color={suit} roughness={0.86} />
          </mesh>
        ))}
        {/* Lap */}
        <mesh position={[0, 0.74, 0.06]} rotation={[0.42, 0, 0]} castShadow>
          <cylinderGeometry args={[0.2, 0.19, 0.34, 20]} />
          <meshStandardMaterial color={suit} roughness={0.88} />
        </mesh>
      </group>

      {children}
    </group>
  );
}

/** One arm, reaching from the shoulder to a point on the table. */
function Arm({
  side,
  suit,
  gloved = false,
  clench = 0,
  reducedMotion,
}: {
  side: -1 | 1;
  suit: string;
  gloved?: boolean;
  clench?: number;
  reducedMotion: boolean;
}) {
  const fingers = useRef<THREE.Group>(null);

  useFrame(() => {
    if (!fingers.current) return;
    const target = reducedMotion ? clench * 0.5 : clench;
    fingers.current.rotation.x = THREE.MathUtils.lerp(
      fingers.current.rotation.x,
      -0.15 - target * 0.75,
      0.1
    );
  });

  return (
    <group position={[side * 0.185, 1.2, 0]}>
      {/* Upper arm, angled down and forward toward the table. */}
      <group rotation={[0.62, 0, side * 0.22]}>
        <mesh position={[0, -0.14, 0]} castShadow>
          <capsuleGeometry args={[0.055, 0.22, 6, 14]} />
          <meshStandardMaterial color={suit} roughness={0.86} />
        </mesh>
        {/* Forearm, levelling out onto the tabletop. The reach is set so the
            hands land ON the table rather than short of its far edge. */}
        <group position={[0, -0.28, 0]} rotation={[-1.42, 0, 0]}>
          <mesh position={[0, -0.14, 0]} castShadow>
            <capsuleGeometry args={[0.048, 0.24, 6, 14]} />
            <meshStandardMaterial color={suit} roughness={0.86} />
          </mesh>
          {/* Cuff */}
          <mesh position={[0, -0.27, 0]}>
            <cylinderGeometry args={[0.05, 0.05, 0.03, 16]} />
            <meshStandardMaterial color={C.shirt} roughness={0.8} />
          </mesh>

          {/* Hand, laid flat on the tabletop. */}
          <group position={[0, -0.31, 0]} rotation={[1.42, 0, 0]}>
            <mesh position={[0, 0, 0.03]} scale={[1, 0.55, 1]} castShadow>
              <sphereGeometry args={[0.055, 20, 16]} />
              <meshStandardMaterial color={gloved ? C.glove : C.skin} roughness={gloved ? 0.5 : 0.72} />
            </mesh>
            {gloved && (
              // Fingerless glove cuff at the wrist, matching the real shell.
              <mesh position={[0, 0, -0.03]}>
                <cylinderGeometry args={[0.052, 0.052, 0.05, 18]} />
                <meshStandardMaterial color={C.glove} roughness={0.45} />
              </mesh>
            )}
            <group ref={fingers} position={[0, 0, 0.075]}>
              {[-0.033, -0.011, 0.011, 0.033].map((x, i) => (
                <group key={x} position={[x, 0, 0]}>
                  {/* Gloved proximal section, bare tip — the real glove is
                      fingerless, and this is the same shape as the 3D model
                      on the device page. */}
                  <mesh position={[0, 0, 0.028]} castShadow>
                    <capsuleGeometry args={[0.0105, 0.04, 4, 10]} />
                    <meshStandardMaterial
                      color={gloved ? C.glove : C.skin}
                      roughness={gloved ? 0.5 : 0.72}
                    />
                  </mesh>
                  <mesh position={[0, 0, 0.068]} castShadow>
                    <capsuleGeometry args={[0.0098, 0.036, 4, 10]} />
                    <meshStandardMaterial color={C.skin} roughness={0.72} />
                  </mesh>
                  {gloved && i === 0 && (
                    // MAX30102 at the index fingertip, as on the real glove.
                    <mesh position={[0, -0.009, 0.086]}>
                      <sphereGeometry args={[0.008, 12, 10]} />
                      <meshStandardMaterial
                        color={CHANNEL_COLORS.hrv}
                        emissive={CHANNEL_COLORS.hrv}
                        emissiveIntensity={1.6}
                      />
                    </mesh>
                  )}
                  {gloved && (
                    // Flex strip along the dorsal surface.
                    <mesh position={[0, 0.011, 0.028]}>
                      <boxGeometry args={[0.007, 0.003, 0.042]} />
                      <meshStandardMaterial
                        color={CHANNEL_COLORS.clench}
                        emissive={CHANNEL_COLORS.clench}
                        emissiveIntensity={0.3 + clench * 1.6}
                      />
                    </mesh>
                  )}
                </group>
              ))}
            </group>
            {/* Thumb */}
            <mesh position={[side * -0.05, 0.004, 0.045]} rotation={[0.9, 0, side * 0.7]} castShadow>
              <capsuleGeometry args={[0.0115, 0.038, 4, 10]} />
              <meshStandardMaterial color={gloved ? C.glove : C.skin} roughness={0.6} />
            </mesh>
          </group>
        </group>
      </group>
    </group>
  );
}

// ---------------------------------------------------------------------------
// Set dressing.
// ---------------------------------------------------------------------------

function Room() {
  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 0]} receiveShadow>
        <planeGeometry args={[14, 14]} />
        <meshStandardMaterial color={C.floor} roughness={0.95} />
      </mesh>
      <mesh position={[0, 1.7, -2.1]} receiveShadow>
        <planeGeometry args={[14, 5]} />
        <meshStandardMaterial color={C.wall} roughness={1} />
      </mesh>
    </group>
  );
}

function Table() {
  return (
    <group>
      <mesh position={[0, 0.735, 0]} castShadow receiveShadow>
        <boxGeometry args={[1.75, 0.05, 0.86]} />
        <meshStandardMaterial color={C.table} roughness={0.62} />
      </mesh>
      <mesh position={[0, 0.705, 0]}>
        <boxGeometry args={[1.76, 0.018, 0.87]} />
        <meshStandardMaterial color={C.tableEdge} roughness={0.7} />
      </mesh>
      {[
        [-0.78, -0.35],
        [0.78, -0.35],
        [-0.78, 0.35],
        [0.78, 0.35],
      ].map(([x, z]) => (
        <mesh key={`${x}${z}`} position={[x, 0.35, z]} castShadow>
          <boxGeometry args={[0.05, 0.7, 0.05]} />
          <meshStandardMaterial color={C.tableEdge} roughness={0.75} />
        </mesh>
      ))}
    </group>
  );
}

function Chair({ x, z, rot }: { x: number; z: number; rot: number }) {
  return (
    <group position={[x, 0, z]} rotation={[0, rot, 0]}>
      <mesh position={[0, 0.44, 0]} castShadow>
        <boxGeometry args={[0.42, 0.05, 0.4]} />
        <meshStandardMaterial color={C.chair} roughness={0.85} />
      </mesh>
      <mesh position={[0, 0.68, -0.18]} castShadow>
        <boxGeometry args={[0.4, 0.44, 0.05]} />
        <meshStandardMaterial color={C.chair} roughness={0.85} />
      </mesh>
    </group>
  );
}

/** The interviewer's handheld microphone. */
function Microphone({ reducedMotion }: { reducedMotion: boolean }) {
  const g = useRef<THREE.Group>(null);
  useFrame(({ clock }) => {
    if (reducedMotion || !g.current) return;
    g.current.rotation.z = -0.42 + Math.sin(clock.elapsedTime * 0.8) * 0.015;
  });
  return (
    <group ref={g} position={[0.28, 0.99, 0.14]} rotation={[0.1, 0, -0.42]}>
      <mesh castShadow>
        <capsuleGeometry args={[0.023, 0.17, 6, 14]} />
        <meshStandardMaterial color={C.mic} roughness={0.5} metalness={0.35} />
      </mesh>
      <mesh position={[0, 0.125, 0]}>
        <boxGeometry args={[0.062, 0.062, 0.062]} />
        <meshStandardMaterial color="#F4F3EF" roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.175, 0]}>
        <sphereGeometry args={[0.032, 20, 16]} />
        <meshStandardMaterial color={C.mic} roughness={0.65} />
      </mesh>
    </group>
  );
}

// ---------------------------------------------------------------------------
// The merge: two channels resolving into one signal.
// ---------------------------------------------------------------------------

function Tube({
  a,
  b,
  color,
  opacity,
  radius = 0.007,
}: {
  a: THREE.Vector3;
  b: THREE.Vector3;
  color: string;
  opacity: number;
  radius?: number;
}) {
  const { position, quaternion, length } = useMemo(() => {
    const dir = b.clone().sub(a);
    const len = dir.length();
    const q = new THREE.Quaternion().setFromUnitVectors(
      new THREE.Vector3(0, 1, 0),
      dir.clone().normalize()
    );
    return { position: a.clone().add(b).multiplyScalar(0.5), quaternion: q, length: len };
  }, [a, b]);
  if (length < 1e-4) return null;
  return (
    <mesh position={position} quaternion={quaternion}>
      <cylinderGeometry args={[radius, radius, length, 8]} />
      <meshBasicMaterial color={color} transparent opacity={opacity} depthWrite={false} />
    </mesh>
  );
}

function MergeSignal({
  progress,
  manX,
  manZ,
}: {
  progress: number;
  manX: number;
  manZ: number;
}) {
  const t = ramp(progress, 0.76, 0.9);
  if (t < 0.01) return null;

  // Source points: the chest (the physiological channel) and the hand under
  // the table (the grip channel). They subtract into one signal.
  const chest = new THREE.Vector3(manX + 0.05, 1.09, manZ + 0.06);
  const hand = new THREE.Vector3(manX + 0.19, 0.79, manZ + 0.34);
  const meet = new THREE.Vector3(manX + 0.46, 1.0, manZ + 0.62);

  return (
    <group>
      <Tube
        a={chest}
        b={chest.clone().lerp(meet, t)}
        color={SUPPRESSION_DIVERGING.positive}
        opacity={t * 0.95}
      />
      <Tube
        a={hand}
        b={hand.clone().lerp(meet, t)}
        color={SUPPRESSION_DIVERGING.negative}
        opacity={t * 0.95}
      />
      <mesh position={meet} scale={t}>
        <sphereGeometry args={[0.038, 20, 16]} />
        <meshBasicMaterial color={SUPPRESSION_DIVERGING.positive} />
      </mesh>
      <mesh position={meet} scale={t * 2.6}>
        <sphereGeometry args={[0.038, 16, 12]} />
        <meshBasicMaterial
          color={SUPPRESSION_DIVERGING.positive}
          transparent
          opacity={0.18 * t}
          depthWrite={false}
        />
      </mesh>
    </group>
  );
}

// ---------------------------------------------------------------------------
// Camera. One keyframe per beat boundary.
// ---------------------------------------------------------------------------

const MAN_X = -0.62;
/**
 * The interviewee's group sits at z = MAN_Z, so every look-at target below is
 * expressed relative to it. An earlier pass aimed the camera at z ≈ 0 while
 * the figure was at z = -0.45, which framed the back of his shoulder for the
 * entire face beat — the shot was pointed half a metre past him.
 */
const MAN_Z = -0.76;

/** Approximate world anchors on the figure, in one place. */
const A = {
  face: [MAN_X, 1.43, MAN_Z + 0.1] as [number, number, number],
  chest: [MAN_X + 0.05, 1.09, MAN_Z + 0.06] as [number, number, number],
  hand: [MAN_X + 0.2, 0.8, MAN_Z + 0.52] as [number, number, number],
  room: [0, 1.05, -0.1] as [number, number, number],
};

const KEYS: { at: number; pos: [number, number, number]; look: [number, number, number] }[] = [
  // 1 — the room: both figures, the table, the microphone
  { at: 0.0, pos: [0.62, 1.82, 2.35], look: A.room },
  // 2 — in to his face, from the front-right
  { at: 0.16, pos: [0.05, 1.6, 0.72], look: A.face },
  { at: 0.32, pos: [-0.24, 1.52, 0.18], look: A.face },
  // 3 — down and through the chest
  { at: 0.5, pos: [-0.26, 1.3, 0.06], look: A.chest },
  { at: 0.62, pos: [-0.34, 1.16, -0.16], look: A.chest },
  // 4 — out and down to the hand on the table
  { at: 0.74, pos: [-0.12, 1.06, 0.34], look: A.hand },
  // 5 — the gap between the two channels
  { at: 0.88, pos: [0.24, 1.22, 0.82], look: [MAN_X + 0.3, 0.98, MAN_Z + 0.4] },
  // 6 — pull back to the room
  { at: 1.0, pos: [0.66, 1.78, 2.2], look: A.room },
];

function CameraRig({ progress }: { progress: number }) {
  const { camera } = useThree();
  useFrame(() => {
    let i = 0;
    while (i < KEYS.length - 2 && progress > KEYS[i + 1].at) i++;
    const a = KEYS[i];
    const b = KEYS[i + 1];
    const t = ramp(progress, a.at, b.at);
    camera.position.set(
      THREE.MathUtils.lerp(a.pos[0], b.pos[0], t),
      THREE.MathUtils.lerp(a.pos[1], b.pos[1], t),
      THREE.MathUtils.lerp(a.pos[2], b.pos[2], t)
    );
    camera.lookAt(
      THREE.MathUtils.lerp(a.look[0], b.look[0], t),
      THREE.MathUtils.lerp(a.look[1], b.look[1], t),
      THREE.MathUtils.lerp(a.look[2], b.look[2], t)
    );
  });
  return null;
}

// ---------------------------------------------------------------------------

function Scene({ progress, reducedMotion }: { progress: number; reducedMotion: boolean }) {
  // Beat envelopes.
  const sweat = ramp(progress, 0.14, 0.26) * (1 - ramp(progress, 0.52, 0.62));
  const inside = ramp(progress, 0.36, 0.5) * (1 - ramp(progress, 0.66, 0.74));
  const chestOpacity = 1 - inside * 0.92;
  const clench = ramp(progress, 0.6, 0.74);
  // Rate rises as the scene goes inward — the visual claim the copy makes
  // ("the heart is going") and nothing more. It is not a measurement and the
  // page never presents it as one.
  const bpm = 78 + inside * 34;

  return (
    <>
      <ambientLight intensity={0.78} />
      <directionalLight
        position={[2.6, 4.2, 3]}
        intensity={1.5}
        castShadow
        shadow-mapSize={[1024, 1024]}
        shadow-camera-left={-3}
        shadow-camera-right={3}
        shadow-camera-top={3}
        shadow-camera-bottom={-3}
      />
      <directionalLight position={[-3, 2, 1.5]} intensity={0.45} color="#CBDCF2" />
      {/* Warm rim from behind so the figures keep an edge against the wall. */}
      <directionalLight position={[-1, 2.4, -3]} intensity={0.85} color="#FFEFD8" />
      {/* Wall wash, so the back wall does not read as a grey slab. */}
      <directionalLight position={[0, 2, 4]} intensity={0.55} color="#FFFFFF" />

      <CameraRig progress={progress} />

      <Room />
      <Table />
      <Chair x={MAN_X} z={MAN_Z - 0.16} rot={0.42} />
      <Chair x={0.62} z={0.98} rot={Math.PI - 0.3} />

      {/* Interviewee */}
      {/* Angled toward the interviewer, not square to the lens — he is
          talking to her, and a figure staring down the camera reads as a
          portrait rather than a conversation. */}
      <group position={[MAN_X, 0, MAN_Z]} rotation={[0, 0.42, 0]}>
        <Figure
          suit={C.suitGrey}
          bearded
          sweat={sweat}
          chestOpacity={chestOpacity}
          reducedMotion={reducedMotion}
        >
          <Arm side={-1} suit={C.suitGrey} reducedMotion={reducedMotion} />
          <Arm side={1} suit={C.suitGrey} gloved clench={clench} reducedMotion={reducedMotion} />
          {/* Inside the chest. */}
          <group position={[0.055, 1.09, 0.055]}>
            <Heart visible={inside} bpm={bpm} reducedMotion={reducedMotion} />
          </group>
        </Figure>
      </group>

      {/* Interviewer, back to camera */}
      <group position={[0.62, 0, 0.76]} rotation={[0, Math.PI - 0.3, 0]}>
        <Figure suit={C.suitNavy} ponytail facingAway reducedMotion={reducedMotion}>
          <Arm side={-1} suit={C.suitNavy} reducedMotion={reducedMotion} />
          <Arm side={1} suit={C.suitNavy} reducedMotion={reducedMotion} />
          <Microphone reducedMotion={reducedMotion} />
        </Figure>
      </group>

      <MergeSignal progress={progress} manX={MAN_X} manZ={MAN_Z} />
    </>
  );
}

export default function InterviewScene({ progress, reducedMotion = false }: InterviewSceneProps) {
  return (
    <Canvas
      shadows
      dpr={[1, 1.75]}
      camera={{ fov: 40, position: [0.62, 1.82, 2.35] }}
      gl={{ antialias: true, alpha: true }}
      resize={{ debounce: 0, scroll: false }}
    >
      <Scene progress={progress} reducedMotion={reducedMotion} />
    </Canvas>
  );
}
