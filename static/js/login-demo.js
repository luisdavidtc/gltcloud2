(() => {
    const root = document.querySelector('.demo');
    if (!root || !Element.prototype.animate) return;
    const controls = root.querySelector('.demo-controls');
    const tabs = [...controls.querySelectorAll('[aria-controls]')];
    const toggle = controls.querySelector('.demo-toggle');
    const wide = matchMedia('(min-width: 860px)');
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    const duration = 5500;
    const ease = 'cubic-bezier(.22,.8,.25,1)';
    let playing = !reduced.matches;
    let current = 0;
    let tracks = [];
    let still = false;

    // All timings are relative to the start of the selected scene.
    function animate(element, delay, length, frames, easing = ease) {
        const track = element.animate(frames, {delay, duration: length, fill: 'both', easing});
        track.pause();
        tracks.push(track);
        return track;
    }

    function enter(element, delay, transform = 'translateY(2cqw)') {
        animate(element, delay, 480, [
            {opacity: 0, transform}, {opacity: 1, transform: 'none'}
        ]);
    }

    function sales(scene) {
        scene.querySelectorAll('.demo-products div').forEach((card, i) => {
            enter(card, 220 + i * 170, 'translateY(5cqw) scale(.85)');
            if (i === 2) return;
            const start = 1100 + i * 850;
            const product = card.querySelector('svg');
            animate(product, start, 710, [
                {transform: 'none'}, {transform: 'translateY(-1.2cqw) scale(1.12)'}, {transform: 'none'}
            ]);
            const flying = product.cloneNode(true);
            flying.classList.add('demo-fly');
            card.append(flying);
            animate(flying, start, 600, [
                {opacity: 0, transform: 'none'},
                {opacity: 1, transform: 'translate(8cqw,-6cqw) scale(.86)', offset: .32},
                {opacity: 0, transform: `translate(${50 - i * 17}cqw,${i * 6 - 2}cqw) scale(.3)`}
            ], 'ease-in-out');
        });
        scene.querySelectorAll('.demo-cart div').forEach((row, i) =>
            enter(row, 1560 + i * 800, 'translateX(-3cqw)'));
        animate(scene.querySelector('.demo-pointer'), 2920, 1080, [
            {opacity: 0, transform: 'translate(12cqw,6cqw)'},
            {opacity: 1, transform: 'none', offset: .55},
            {opacity: 1, transform: 'scale(.8)', offset: .75},
            {opacity: 0, transform: 'scale(1)'}
        ], 'ease-in-out');
        animate(scene.querySelector('.demo-pay'), 3550, 430, [
            {transform: 'none'}, {transform: 'scale(.91)'}, {transform: 'none'}
        ], 'ease-in-out');
    }

    function inventory(scene) {
        scene.querySelectorAll('.demo-levels i').forEach((bar, i) => {
            bar.style.transformOrigin = 'left';
            animate(bar, 380 + i * 240, 1100, {transform: ['scaleX(0)', 'scaleX(1)']});
        });
        const parcel = scene.querySelector('.demo-route svg');
        animate(parcel, 1350, 480, {opacity: [0, 1]});
        animate(parcel, 1950, 1920, {transform: [
            'translateX(0)', 'translate(20cqw,-2cqw) rotate(9deg)', 'translateX(43cqw)'
        ]}, 'ease-in-out');
    }

    function buying(scene) {
        scene.querySelectorAll('.demo-order i').forEach((tick, i) =>
            enter(tick, 520 + i * 550, 'scale(.25)'));
        animate(scene.querySelector('.demo-stamp'), 2400, 620, [
            {opacity: 0, transform: 'translateY(-12cqw) scale(2) rotate(9deg)'},
            {opacity: 1, transform: 'scale(.9) rotate(-5deg)', offset: .75},
            {opacity: 1, transform: 'rotate(-5deg)'}
        ], 'ease-in');
        scene.querySelectorAll('.demo-order em').forEach((count, i) =>
            enter(count, 3270 + i * 230, 'translateY(1.5cqw)'));
    }

    function repairs(scene) {
        const ticket = scene.querySelector('.demo-ticket');
        const [diagnosis, done] = ticket.querySelectorAll('span');
        animate(ticket, 240, 4040, [
            {opacity: 0, transform: 'translateY(3cqw)'},
            {opacity: 1, transform: 'none', offset: .1},
            {transform: 'none', offset: .36, easing: ease},
            {transform: 'translateX(33.33cqw)', offset: .56},
            {transform: 'translateX(33.33cqw)', offset: .78, easing: ease},
            {transform: 'translateX(66.66cqw)'}
        ], 'linear');
        animate(diagnosis, 700, 1130, {opacity: [0, 1, 1, 0]}, 'linear');
        enter(done, 4270);
    }

    function sync() {
        const run = playing && wide.matches && !document.hidden;
        toggle.setAttribute('aria-label', playing ? 'Pausar' : 'Reproducir');
        toggle.title = toggle.getAttribute('aria-label');
        for (const track of tracks) {
            // Replaying a finished effect would restart it out of sync with the clock.
            if (track.playState === 'finished') continue;
            if (run) track.play();
            else track.pause();
        }
    }

    function select(index) {
        for (const track of tracks) {
            track.onfinish = null;
            track.cancel();
        }
        tracks = [];
        root.querySelectorAll('.demo-fly').forEach(copy => copy.remove());
        current = index;
        tabs.forEach((tab, i) => {
            tab.setAttribute('aria-pressed', String(i === index));
            document.getElementById(tab.getAttribute('aria-controls')).hidden = i !== index;
        });
        const scene = root.querySelector('article:not([hidden])');
        const clock = animate(tabs[index].querySelector('i'), 0, duration,
            {transform: ['scaleX(0)', 'scaleX(1)']}, 'linear');
        clock.onfinish = () => select((index + 1) % tabs.length);
        animate(scene, 0, duration, [
            {opacity: 0, transform: 'translateY(8px)'},
            {opacity: 1, transform: 'none', offset: .055},
            {opacity: 1, transform: 'none', offset: .955},
            {opacity: 0, transform: 'translateY(-6px)'}
        ], 'linear');
        [sales, inventory, buying, repairs][index](scene);
        const notice = scene.querySelector('.demo-notice');
        if (notice) enter(notice, 4020, 'translateY(4cqw) scale(.93)');
        // Manual navigation while paused presents a complete, still illustration.
        still = !playing;
        if (still) tracks.forEach(track => { track.currentTime = 4850; });
        sync();
    }

    tabs.forEach((tab, i) => tab.addEventListener('click', () => select(i)));
    toggle.addEventListener('click', () => {
        playing = !playing;
        if (still) select(current);
        else sync();
    });
    document.addEventListener('visibilitychange', sync);
    wide.addEventListener('change', sync);
    reduced.addEventListener('change', () => {
        if (reduced.matches) {
            playing = false;
            select(current);
        }
    });
    controls.hidden = false;
    select(0);
})();
