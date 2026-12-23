// The page works without this. It lets you move along the lap, adds the copy buttons and plays each jump's change once.

// The lap: a picture every 60 ft, and where each one is on the map, in percent from the left and the top.
const spots = [[43.2,60.9],[45.1,62.9],[47.0,65.1],[48.9,67.3],[51.2,69.2],[54.0,70.1],[56.6,69.1],[58.3,66.8],[59.7,64.0],[61.1,61.7],[62.5,59.3],[63.8,56.9],[64.7,54.2],[64.6,51.5],[62.4,50.2],[60.1,51.6],[58.4,53.7],[56.9,56.0],[55.3,58.0],[53.2,59.9],[50.5,60.3],[49.1,58.1],[49.6,55.5],[50.7,53.1],[52.1,50.5],[53.5,48.6],[54.9,46.2],[56.2,43.8],[57.4,41.6],[59.1,39.6],[61.6,39.3],[64.1,40.2],[66.5,41.0],[69.0,41.9],[71.5,42.9],[73.9,44.0],[76.5,44.9],[78.9,44.1],[80.3,42.0],[81.7,39.8],[83.1,37.4],[84.4,35.9],[85.8,34.1],[87.2,32.5],[87.8,30.5],[86.6,28.6],[84.6,27.1],[82.5,25.7],[80.5,24.3],[78.6,23.1],[76.7,21.7],[74.6,20.5],[72.3,21.0],[70.8,22.5],[69.3,23.9],[67.8,25.2],[66.2,27.2],[64.3,28.5],[62.1,29.4],[59.8,28.8],[59.0,26.6],[59.3,24.4],[60.1,22.4],[61.1,20.2],[62.1,18.8],[63.1,17.0],[63.9,15.4],[63.1,13.7],[61.1,12.6],[58.8,11.9],[56.7,11.0],[54.5,10.0],[52.3,9.2],[50.2,8.4],[48.1,7.7],[45.9,8.3],[44.6,9.9],[43.6,11.6],[42.5,13.5],[41.3,15.2],[40.1,17.3],[38.9,19.2],[38.9,21.3],[40.5,22.8],[42.3,24.1],[44.0,25.5],[45.8,27.1],[47.7,28.5],[49.0,30.5],[48.5,32.9],[47.3,35.1],[46.3,37.6],[44.7,39.6],[42.2,39.7],[40.2,38.4],[38.3,36.9],[36.4,35.7],[34.5,34.2],[32.6,32.9],[30.8,31.3],[28.6,30.3],[26.3,31.1],[24.8,33.0],[23.4,35.0],[21.9,37.0],[20.9,39.1],[21.9,41.1],[23.6,42.8],[25.4,44.5],[27.2,45.6],[29.0,47.4],[30.9,49.1],[32.7,50.7],[34.6,52.2],[36.6,54.3],[38.5,56.2],[40.5,58.1],[42.5,60.1]];
const ride = document.querySelector('.ride'), slider = ride.querySelector('input'), flag = ride.querySelector('.flag');
const map = document.querySelector('.map'), dot = map.querySelector('.dot'), view = document.querySelector('.view img');
let asked = 0, shown = 0;

function go(i) {
  const feet = i * 60, turn = ++asked, next = new Image();
  slider.value = i;
  slider.setAttribute('aria-valuetext', `${feet} feet`);
  flag.textContent = `${feet.toLocaleString('en')} ft`;
  ride.style.setProperty('--at', `${i / slider.max * 100}%`);
  [dot.style.left, dot.style.top] = spots[i].map(v => `${v}%`);
  next.src = `img/lap/${i}.webp`;
  next.decode().then(() => { if (turn > shown) { shown = turn; view.src = next.src; } }, () => {});
}
function drag(e) {
  const box = ride.getBoundingClientRect(), along = (e.clientX - box.left) / box.width;
  go(Math.round(Math.min(1, Math.max(0, along)) * slider.max));
}
slider.hidden = document.querySelector('.where span').hidden = false;
ride.classList.add('live');
slider.addEventListener('input', () => go(+slider.value));
ride.addEventListener('pointerdown', e => { if (e.button) return; e.preventDefault(); ride.setPointerCapture(e.pointerId); slider.focus({ preventScroll: true, focusVisible: false }); drag(e); });
ride.addEventListener('pointermove', e => { if (ride.hasPointerCapture(e.pointerId)) drag(e); });
map.addEventListener('click', e => {
  const box = map.getBoundingClientRect();
  const far = ([x, y]) => Math.hypot(box.left + x / 100 * box.width - e.clientX, box.top + y / 100 * box.height - e.clientY);
  go(spots.reduce((best, spot, i) => far(spot) < far(spots[best]) ? i : best, 0));
});

for (const box of document.querySelectorAll('.cmd')) {
  const code = box.querySelector('code'), button = document.createElement('button');
  const say = (text, name) => { button.textContent = text; button.setAttribute('aria-label', name); };
  const rest = () => say('Copy', `Copy ${code.textContent}`);
  button.type = 'button';
  button.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(code.textContent); say('Copied', 'Copied'); }
    catch { getSelection().selectAllChildren(code); say('Selected', 'Selected, ready to copy'); }
    setTimeout(rest, 1600);
  });
  rest();
  box.append(button);
}

// Each jump is drawn as it ends up. The first time it comes into view it starts as it was and settles into that.
if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
  const seen = new IntersectionObserver(entries => {
    for (const { isIntersecting, target } of entries) if (isIntersecting) {
      seen.unobserve(target);
      const move = document.createElementNS('http://www.w3.org/2000/svg', 'animate'), was = target.dataset.was;
      const how = { attributeName: 'd', values: [was, was, target.getAttribute('d')].join(';'), keyTimes: '0;.4;1', calcMode: 'spline', keySplines: '0 0 1 1;.3 0 .1 1', dur: '1.6s', begin: 'indefinite' };
      for (const name in how) move.setAttribute(name, how[name]);
      target.append(move);
      move.beginElement();
    }
  });
  document.querySelectorAll('.now').forEach(path => seen.observe(path));
}
