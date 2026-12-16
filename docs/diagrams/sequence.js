// Draws a sequence diagram from `participants` and `steps`, declared by the page.
//   participants: [{name, kind}]   kind: a chip class of diagram.css
//   steps: [{from, to, text}] or [{over, note}]   from/to/over: indexes in participants
addEventListener("DOMContentLoaded", () => {
  const root = document.getElementById("sequence");
  const n = participants.length;
  const centre = (i) => ((i + 0.5) / n) * 100;
  const add = (parent, cls, html) => {
    const el = document.createElement("div");
    el.className = cls;
    if (html) el.innerHTML = html;
    parent.appendChild(el);
    return el;
  };
  const head = add(root, "seq-head");
  head.style.gridTemplateColumns = `repeat(${n}, 1fr)`;
  participants.forEach((p) => add(head, `chip ${p.kind}`, `<b>${p.name}</b>`));
  const lanes = add(root, "seq-lanes");
  participants.forEach((_, i) => (add(lanes, "seq-life").style.left = `${centre(i)}%`));
  let number = 0;
  steps.forEach((s) => {
    const row = add(lanes, "seq-row");
    if (s.note) {
      const note = add(row, "seq-note", s.note);
      note.style.left = `${centre(s.over)}%`;
      return;
    }
    number += 1;
    const lo = Math.min(s.from, s.to);
    const hi = Math.max(s.from, s.to);
    const arrow = add(row, `arrow ${s.to > s.from ? "r" : "l"} seq-arrow`);
    arrow.style.left = `${centre(lo)}%`;
    arrow.style.width = `${centre(hi) - centre(lo)}%`;
    add(arrow, "label", `<span><i>${number}</i>${s.text}</span>`);
    add(arrow, "line");
    add(arrow, "");
  });
});
