// Vue 3D interactive de la carte des accès : agents → outils → serveurs MCP sur trois plans.
// Rotation et zoom à la souris (ou au doigt), clic sur un nœud pour ouvrir sa fiche, et une
// impulsion qui parcourt le lien à chaque appel d'outil. three.js est chargé à la demande.
import { useEffect, useMemo, useRef } from "react";
import { useTheme } from "../theme";
import { useNavigate } from "react-router-dom";
import * as THREE from "three";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { AccessMap } from "../api";
import { PHASE } from "../ui";
import { t as tr } from "../i18n";

type Kind = "read" | "write" | "approval" | "refused";
type Link = AccessMap["links"][number] & { kinds?: Record<string, string> };

function cssVar(name: string, fallback: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

function kindOf(l: Link): Kind {
  const kinds = l.kinds ?? {};
  if (!l.allowed.length && !l.approval.length) return "refused";
  if (l.allowed.some((a) => kinds[a] && kinds[a] !== "read")) return "write";
  return l.approval.length ? "approval" : "read";
}

const LABEL: Record<Kind, string> = { read: tr("lecture"), write: tr("écriture"), approval: tr("sur approbation"), refused: tr("refusé") };

export default function AccessGraph3D({ map }: { map: AccessMap }) {
  const host = useRef<HTMLDivElement>(null);
  const nav = useNavigate();
  const pulseRef = useRef<(id: string) => void>(() => {});
  // La carte est rechargée à chaque événement d'audit : on ne reconstruit la scène que si sa
  // structure change, et la caméra garde la position choisie par l'utilisateur.
  const shape = JSON.stringify([map.agents, map.tools, map.links]);
  const stable = useMemo(() => map, [shape]); // eslint-disable-line react-hooks/exhaustive-deps
  const view = useRef<{ pos: THREE.Vector3; target: THREE.Vector3; touched: boolean } | null>(null);
  const theme = useTheme(); // les couleurs sont lues une fois : on redessine au changement de thème

  useEffect(() => {
    const el = host.current!;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const colors: Record<Kind, string> = {
      read: cssVar("--series-1", "#2a78d6"), write: cssVar("--series-2", "#eb6834"),
      approval: cssVar("--series-3", "#1baf7a"), refused: cssVar("--muted", "#888"),
    };
    const line = cssVar("--line", "#ddd"), accent = cssVar("--accent", "#8a3b2e");

    const w = el.clientWidth, h = el.clientHeight;
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, w / h, 1, 5000);
    camera.position.copy(view.current?.pos ?? new THREE.Vector3(-260, 260, 900));
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    renderer.setSize(w, h);
    el.appendChild(renderer.domElement);
    const labels = new CSS2DRenderer();
    labels.setSize(w, h);
    labels.domElement.className = "g3d-labels";
    el.appendChild(labels.domElement);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    if (view.current) controls.target.copy(view.current.target);
    controls.autoRotate = !reduce && !(view.current?.touched) && !el.matches(":hover");
    controls.autoRotateSpeed = 0.6;
    // Rotation douce seulement quand on ne vise rien : arrêt au survol, définitif après une manipulation.
    let touched = view.current?.touched ?? false;
    controls.addEventListener("start", () => { touched = true; controls.autoRotate = false; });
    el.addEventListener("pointerenter", () => { controls.autoRotate = false; });
    el.addEventListener("pointerleave", () => { controls.autoRotate = !reduce && !touched; });

    scene.add(new THREE.AmbientLight(0xffffff, 1.6));
    const sun = new THREE.DirectionalLight(0xffffff, 1.8);
    sun.position.set(300, 500, 400);
    scene.add(sun);

    // Trois plans : agents (gauche), outils (centre), serveurs (droite). Profondeur en z.
    const servers = [...new Set(stable.tools.map((t) => (t as { server?: string }).server ?? t.name))];
    const place = (i: number, n: number, x: number) => {
      const ang = (i / Math.max(1, n)) * Math.PI * 2;
      const r = n > 1 ? 70 + n * 18 : 0;
      return new THREE.Vector3(x, Math.sin(ang) * r, Math.cos(ang) * r);
    };
    const pos = new Map<string, THREE.Vector3>();
    const clickable: THREE.Mesh[] = [];
    const nodeMesh = new Map<string, THREE.Mesh>();

    const addNode = (id: string, p: THREE.Vector3, geo: THREE.BufferGeometry, color: string, text: string, sub: string, route?: string) => {
      const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color, roughness: 0.45, metalness: 0.1 }));
      mesh.position.copy(p);
      mesh.userData = { route, id };
      scene.add(mesh);
      clickable.push(mesh);
      nodeMesh.set(id, mesh);
      pos.set(id, p);
      const div = document.createElement("div");
      div.className = route ? "g3d-label link" : "g3d-label";
      if (route) div.addEventListener("click", () => nav(route)); // l'étiquette est cliquable aussi
      div.innerHTML = `<b></b><span></span>`;
      (div.firstChild as HTMLElement).textContent = text;
      (div.lastChild as HTMLElement).textContent = sub;
      const label = new CSS2DObject(div);
      label.center.set(0.5, 1); // étiquette au-dessus de la forme, sans la recouvrir
      label.position.set(0, 24, 0);
      mesh.add(label);
    };

    const ok = cssVar("--ok", "#2f7d4f"), warn = cssVar("--warn", "#a76a10"), bad = cssVar("--bad", "#b3261e"), muted = cssVar("--muted", "#6f6a62");
    const gradeColor = (g?: string) => (g === "A" || g === "B" ? ok : g === "C" || g === "D" ? warn : g ? bad : accent);
    stable.agents.forEach((a, i) => addNode(`a:${a.name}`, place(i, stable.agents.length, -340), new THREE.SphereGeometry(18, 32, 16),
      gradeColor((a as { risk?: string }).risk), a.name, tr("agent · risque {grade} · {phase}", { grade: (a as { risk?: string }).risk ?? "?", phase: PHASE[a.phase]?.[1] ?? a.phase }), `/agents/${a.name}`));
    stable.tools.forEach((t, i) => addNode(`t:${t.name}`, place(i, stable.tools.length, 0), new THREE.BoxGeometry(28, 28, 28),
      muted, t.name, t.managed ? tr("outil géré par Garnison") : tr("outil externe"), `/outils/${t.name}`));
    servers.forEach((s, i) => addNode(`s:${s}`, place(i, servers.length, 340), new THREE.CylinderGeometry(14, 14, 30, 24),
      new THREE.Color(muted).lerp(new THREE.Color(cssVar("--bg", "#f6f5f2")), 0.4).getStyle(), s, s.startsWith("garnison-tool-") ? tr("serveur MCP (réseau des outils)") : tr("serveur MCP externe")));

    // Liens : couleur ET motif (pointillés pour « sur approbation » et « refusé »).
    const edges = new Map<string, { a: THREE.Vector3; b: THREE.Vector3; mat: THREE.LineBasicMaterial | THREE.LineDashedMaterial; base: string }>();
    const addEdge = (id: string, from: string, to: string, color: string, dashed: boolean, opacity = 0.9) => {
      const a = pos.get(from), b = pos.get(to);
      if (!a || !b) return;
      const curve = new THREE.QuadraticBezierCurve3(a, new THREE.Vector3((a.x + b.x) / 2, (a.y + b.y) / 2 + 40, (a.z + b.z) / 2), b);
      const geo = new THREE.BufferGeometry().setFromPoints(curve.getPoints(40));
      const mat = dashed
        ? new THREE.LineDashedMaterial({ color, dashSize: 10, gapSize: 7, transparent: true, opacity })
        : new THREE.LineBasicMaterial({ color, transparent: true, opacity });
      const l = new THREE.Line(geo, mat);
      if (dashed) l.computeLineDistances();
      scene.add(l);
      edges.set(id, { a, b, mat, base: color });
      return curve;
    };
    const curves = new Map<string, THREE.QuadraticBezierCurve3>();
    for (const l of stable.links as Link[]) {
      const k = kindOf(l);
      const c = addEdge(`${l.agent}->${l.tool}`, `a:${l.agent}`, `t:${l.tool}`, colors[k], k === "approval" || k === "refused");
      if (c) curves.set(`${l.agent}->${l.tool}`, c);
    }
    for (const t of stable.tools) addEdge(`${t.name}=>srv`, `t:${t.name}`, `s:${(t as { server?: string }).server ?? t.name}`, line, false, 0.6);

    // Impulsions : une sphère lumineuse parcourt le lien à chaque appel d'outil.
    const pulses: { mesh: THREE.Mesh; curve: THREE.QuadraticBezierCurve3; t0: number; id: string }[] = [];
    pulseRef.current = (id: string) => {
      const curve = curves.get(id);
      if (!curve) return;
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(7, 16, 8), new THREE.MeshBasicMaterial({ color: accent }));
      scene.add(mesh);
      pulses.push({ mesh, curve, t0: performance.now(), id });
      const tool = nodeMesh.get(`t:${id.split("->")[1]}`);
      if (tool) (tool.material as THREE.MeshStandardMaterial).emissive = new THREE.Color(accent);
    };

    // Clic sur un nœud → sa fiche.
    const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
    let downAt = { x: 0, y: 0 };
    const onDown = (e: PointerEvent) => { downAt = { x: e.clientX, y: e.clientY }; };
    const onUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y) > 5) return; // c'était une rotation
      const r = renderer.domElement.getBoundingClientRect();
      mouse.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(mouse, camera);
      const hit = ray.intersectObjects(clickable)[0];
      if (hit?.object.userData.route) nav(hit.object.userData.route);
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    let raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      const now = performance.now();
      for (let i = pulses.length - 1; i >= 0; i--) {
        const p = pulses[i], k = (now - p.t0) / 900;
        if (k >= 1) {
          scene.remove(p.mesh);
          const tool = nodeMesh.get(`t:${p.id.split("->")[1]}`);
          if (tool && !pulses.some((q, j) => j !== i && q.id === p.id)) (tool.material as THREE.MeshStandardMaterial).emissive = new THREE.Color(0x000000);
          pulses.splice(i, 1);
        } else p.mesh.position.copy(p.curve.getPoint(k));
      }
      controls.update();
      renderer.render(scene, camera);
      labels.render(scene, camera);
    };
    loop();

    const onResize = () => {
      const W = el.clientWidth, H = el.clientHeight;
      camera.aspect = W / H;
      camera.updateProjectionMatrix();
      renderer.setSize(W, H);
      labels.setSize(W, H);
    };
    window.addEventListener("resize", onResize);

    return () => {
      view.current = { pos: camera.position.clone(), target: controls.target.clone(), touched };
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      controls.dispose();
      renderer.dispose();
      scene.traverse((o) => { if ((o as THREE.Mesh).geometry) (o as THREE.Mesh).geometry.dispose(); });
      el.innerHTML = "";
    };
  }, [stable, nav, theme]);

  // Appels d'outils en direct (même flux que la carte 2D).
  useEffect(() => {
    const es = new EventSource("/v1/events?runs=true", { withCredentials: true });
    es.addEventListener("run", (m) => {
      const e = JSON.parse((m as MessageEvent).data) as { agent: string; type: string; tool?: string };
      if (e.type === "tool.call" && e.tool) pulseRef.current(`${e.agent}->${e.tool.split("_")[0]}`);
    });
    return () => es.close();
  }, []);

  return (
    <div className="card graph-card">
      <div className="graph-legend small">
        <span>● {tr("agent (couleur : note de risque)")}</span><span>■ {tr("outil")}</span><span>▮ {tr("serveur MCP")}</span>
        {(Object.keys(LABEL) as Kind[]).map((k) => <span key={k} className={`g3d-key ${k}`}>{LABEL[k]}</span>)}
        <span>✦ {tr("appel en cours")}</span>
      </div>
      <div ref={host} className="graph g3d" role="img" aria-label={tr("Vue 3D des accès agents, outils, serveurs MCP (voir aussi l'onglet Tableau)")} />
      <div className="small muted" style={{ padding: "6px 14px" }}>{tr("Glisser pour tourner · molette ou pincement pour zoomer · clic sur un nœud pour l'ouvrir")}</div>
    </div>
  );
}
