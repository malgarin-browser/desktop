// SPDX-License-Identifier: GPL-3.0-or-later

// Isolated WebChannel world. Only a qualified overlay's destination is
// previewed locally. Never send page text, form contents or coordinates.
new QWebChannel(qt.webChannelTransport, channel => {
    const intent = channel.objects.intent;
    if (!intent || signal.aborted) return;

    const input = globalThis.vetoInput;
    const veil = document.contentType === 'text/html' && self === top ? createVeil(intent, signal) : null;
    let candidate, restore, expiry, pending, exposed, frame, learnedOrigin, forget;
    let openings = [];
    let approval, revoke, lastProbe = -Infinity;
    function clear() {
        active.disconnect();
        sizes.disconnect();
        openings = [];
        cancelAnimationFrame(frame);
        frame = null;
        clearTimeout(expiry);
        candidate = null;
        pending = exposed = null;
        restore?.();
        restore = null;
    }
    input.reset = () => {
        veil?.reset();
        clear();
        clearTimeout(revoke);
        approval = null;
        clearTimeout(forget);
        learnedOrigin = null;
    };
    input.refresh = () => {
        input.reset();
        veil?.refresh();
        schedule();
    };

    const protectedArea = 'form,dialog,[role=dialog],[role=alertdialog],[aria-modal=true],[popover],' +
        '[inert],[disabled],[aria-disabled=true],[contenteditable],[aria-hidden=true],[download]';

    function invisible(el, style) {
        return Number(style.opacity) <= 0.03 || (
            el.matches('a[href]:empty') && /^https?:$/.test(el.protocol) && el.origin !== location.origin &&
            style.backgroundColor === 'rgba(0, 0, 0, 0)' && style.backgroundImage === 'none' &&
            style.boxShadow === 'none' && getComputedStyle(el, '::before').content === 'none' &&
            getComputedStyle(el, '::after').content === 'none');
    }

    function underneath(layer, x, y) {
        const beneath = document.elementsFromPoint(x, y).find(node => !layer.contains(node) && !node.contains(layer));
        const control = beneath?.closest('a[href],button,[role=button],video,audio');
        if (control && !control.closest(protectedArea) && !control.form &&
            control.checkVisibility({opacityProperty:true, visibilityProperty:true})) return control;
    }

    function trap(el, x, y) {
        // An empty, unpainted external link can have opacity:1. Never infer
        // invisibility from a transparent background alone.
        if (el.closest(protectedArea) || el.closest('video,audio')) return;
        for (let n = 0; n < 3 && el && el !== document.body; ++n, el = el.parentElement) {
            const style = getComputedStyle(el);
            if (style.position !== 'fixed' && style.position !== 'absolute') continue;
            if (!invisible(el, style)) continue;
            const rect = el.getBoundingClientRect();
            if (rect.width * rect.height < innerWidth * innerHeight / 4) continue;
            const control = underneath(el, x, y);
            if (control) return {layer: el, control};
        }
    }

    // The host calls this only after an enforced denial for this gesture.
    // Uncover the control for a real retry; never issue a synthetic click.
    input.uncover = () => {
        if (!candidate || signal.aborted) return;
        const {layer, x, y, href} = candidate;
        candidate = null;
        const hit = document.elementFromPoint(x, y);
        if (!hit || !layer.contains(hit) || layer.href !== href || trap(hit, x, y)?.layer !== layer) return;
        // One enforced diversion can qualify a smaller replacement, but not
        // a new origin or a new document. A preview alone never teaches us.
        if (layer instanceof HTMLAnchorElement && layer.matches('a[href]:empty')) {
            learnedOrigin = layer.origin;
            clearTimeout(forget);
            forget = setTimeout(input.refresh, 30000);
        }
        exposed = layer;
        const style = layer.style;
        const value = style.pointerEvents, priority = style.getPropertyPriority('pointer-events');
        style.setProperty('pointer-events', 'none', 'important');
        restore = () => {
            if (style.pointerEvents === 'none' && style.getPropertyPriority('pointer-events') === 'important')
                style.setProperty('pointer-events', value, priority);
        };
        active.observe(layer, {attributes:true, childList:true});
    };

    function controlHint(el) {
        if (el.closest('video,audio')) return ':media';
        const button = el.closest('button,[role=button],a[href]');
        if (!button) return;
        if (button.hasAttribute('download')) return ':transaction';
        const label = button.getAttribute('aria-label') || button.title || button.textContent;
        if (label.length >= 64) return;
        if (/^(?:sign[ -]?in|log[ -]?in|checkout|check out|pay|download)\b/i.test(label.trim()))
            return ':transaction';
        if (button.matches('a[href]') || (button.form && button.type === 'submit')) return;
        if (/^(?:play|pause|resume|mute|unmute|replay)(?: (?:video|audio|movie|media|stream))?$/i.test(label.trim()))
            return ':media';
    }

    function eligible(layer) {
        if (!(layer instanceof HTMLAnchorElement) || layer.firstChild || !/^https?:$/.test(layer.protocol) ||
            layer.origin === location.origin || layer.username || layer.password || layer.href.length > 4096 ||
            layer.closest(protectedArea) || layer.closest('[role],[aria-label],[aria-labelledby],[title]')) return;
        const css = getComputedStyle(layer);
        if ((css.position !== 'fixed' && css.position !== 'absolute') || css.clipPath !== 'none' ||
            css.transform !== 'none' || css.pointerEvents === 'none' || css.animationName !== 'none' ||
            !invisible(layer, css)) return;
        const rect = layer.getBoundingClientRect();
        if (css.position === 'fixed' && rect.left <= 1 && rect.top <= 1 &&
            rect.right >= innerWidth - 1 && rect.bottom >= innerHeight - 1) return rect;
        if (learnedOrigin === layer.origin && rect.width * rect.height >= innerWidth * innerHeight / 4) return rect;
    }

    function safe(control) {
        if (control instanceof HTMLAnchorElement) {
            const path = control.pathname;
            return control.origin === location.origin && !control.username && !control.password &&
                !control.target && !controlHint(control) && control.innerText.trim() &&
                !/(?:^|\/)(?:oauth2?|authorize|login|logout|sign-?in|checkout|pay(?:ments?)?|downloads?)(?:[./_-]|$)/i.test(path) &&
                !/[?&](?:redirect_uri|client_id|samlrequest|response_type)=/i.test(control.search) &&
                control.href.split('#')[0] !== location.href.split('#')[0];
        }
        return !control.form && controlHint(control) === ':media';
    }

    function opening(layer, control) {
        const box = control.getBoundingClientRect();
        const x = box.left + box.width / 2, y = box.top + box.height / 2;
        if (box.width < 8 || box.height < 8 || x < 0 || y < 0 || x >= innerWidth || y >= innerHeight ||
            document.elementFromPoint(x, y) !== layer || underneath(layer, x, y) !== control || !safe(control)) return;
        // A bounding box must not expose an adjacent button, e.g. inside a
        // wrapping link. Recheck after the asynchronous policy decision too.
        if (control.getClientRects().length !== 1) return;
        for (const px of [box.left + 3, box.right - 3]) {
            for (const py of [box.top + 3, box.bottom - 3]) {
                if (document.elementFromPoint(px, py) !== layer || underneath(layer, px, py) !== control) return;
            }
        }
        return {control, box, x, y};
    }

    function reveal(request) {
        const {layer, href, controls} = request;
        if (!layer.isConnected || layer.href !== href) return;
        const rect = eligible(layer);
        if (!rect) return;
        const holes = [];
        let path = 'polygon(evenodd,0 0,100% 0,100% 100%,0 100%,0 0';
        for (const control of controls) {
            const hole = opening(layer, control);
            if (!hole) continue;
            const {box} = hole;
            const l = `${box.left - rect.left}px`, r = `${box.right - rect.left}px`;
            const t = `${box.top - rect.top}px`, b = `${box.bottom - rect.top}px`;
            path += `,${l} ${t},${r} ${t},${r} ${b},${l} ${b},${l} ${t},0 0`;
            holes.push(hole);
        }
        if (!holes.length) return;
        const style = layer.style;
        const old = style.clipPath, priority = style.getPropertyPriority('clip-path');
        style.setProperty('clip-path', path + ')', 'important');
        const clip = style.clipPath;
        restore = () => {
            if (style.clipPath === clip && style.getPropertyPriority('clip-path') === 'important')
                style.setProperty('clip-path', old, priority);
        };
        exposed = layer;
        active.observe(layer, {attributes:true, childList:true});
        openings = holes;
        for (const {control, x, y} of holes) {
            if (!control.contains(document.elementFromPoint(x, y))) return clear();
            active.observe(control, {attributes:true, childList:true, characterData:true, subtree:true});
            sizes.observe(control);
            for (let parent = control.parentElement; parent; parent = parent.parentElement)
                active.observe(parent, {childList:true, attributes:true, attributeFilter:contextAttributes});
        }
    }

    function preview(layer, controls) {
        // A page may replace a trap on every press. Reuse one exact verdict
        // for a burst, never across source URLs, policy changes or grants.
        // Geometry and control eligibility are checked even on a cache hit.
        const href = layer.href, source = location.href;
        if (approval?.href === href && approval.source === source && performance.now() < approval.until)
            return reveal({layer, controls, href});
        const request = pending = {layer, controls, href};
        approval = request;
        clearTimeout(revoke);
        intent.preview(href, allowed => {
            if (approval !== request) return;
            const current = pending === request;
            if (current) pending = null;
            approval = null;
            if (!allowed || source !== location.href || signal.aborted) return;
            approval = {href, source, until: performance.now() + 1000};
            revoke = setTimeout(() => { approval = null; }, 1000);
            // A press may have beaten the response. Never retarget it.
            if (current) reveal(request);
        });
    }

    // Only inspect controls after finding a plausible trap. Limit geometry
    // work even on infinite feeds. A mouse approach covers later controls.
    function inspect(hint) {
        frame = null;
        if (candidate || restore || pending || signal.aborted || document.hidden) return;
        let layer = hint;
        if (!eligible(layer)) {
            layer = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
            if (layer === hint || !eligible(layer)) return;
        }
        const controls = [];
        let left = 64;
        for (const group of [document.querySelectorAll('button,[role=button],video,audio'), document.links]) {
            for (const control of group) {
                if (control !== layer && !controls.includes(control) && opening(layer, control)) controls.push(control);
                if (controls.length === 8 || !--left) break;
            }
            if (controls.length === 8 || !left) break;
        }
        if (controls.length) preview(layer, controls);
    }

    function schedule(hint) {
        if (frame == null && !candidate && !restore && !signal.aborted)
            frame = requestAnimationFrame(() => inspect(hint));
    }

    function inserted(link) {
        // A directly inserted fixed link can steal a press before the next
        // animation frame. Limit eager layout to once per frame-sized burst.
        const now = performance.now();
        if (link.style.position !== 'fixed' || now - lastProbe < 16) return schedule(link);
        lastProbe = now;
        cancelAnimationFrame(frame);
        inspect(link);
    }

    function changed() {
        if (pending || exposed) clear();
        schedule();
    }

    const contextAttributes = ['role', 'aria-modal', 'aria-hidden', 'aria-disabled', 'inert', 'hidden', 'popover', 'open'];
    const sizes = new ResizeObserver(() => {
        for (const {control, box} of openings) {
            const now = control.getBoundingClientRect();
            if (box.width !== now.width || box.height !== now.height || box.left !== now.left || box.top !== now.top)
                return changed();
        }
    });
    const active = new MutationObserver(changed);
    const additions = new MutationObserver(records => {
        veil?.mutations(records);
        if ((exposed && !exposed.isConnected) || (pending && !pending.layer.isConnected) ||
            (candidate && !candidate.layer.isConnected)) clear();
        if (candidate || exposed || pending) return;
        for (const record of records) {
            if (record.type === 'attributes') {
                if (record.target instanceof HTMLAnchorElement && !record.target.firstChild)
                    return schedule(record.target);
                continue;
            }
            for (const node of record.addedNodes) {
                if (node.nodeType !== 1) continue;
                const link = node.matches('a[href]:empty') ? node :
                    node.firstElementChild && node.querySelector('a[href]:empty');
                if (link) return inserted(link);
                if (node.matches('video,audio,button,[role=button],a[href]')) return schedule();
            }
        }
    });
    additions.observe(document, {subtree:true, childList:true, attributes:true,
        attributeFilter:['href','style','class',...contextAttributes]});
    signal.addEventListener('abort', () => {
        additions.disconnect();
        input.reset();
    }, {once:true});
    addEventListener('pagehide', input.reset, {signal});
    addEventListener('pageshow', () => veil?.refresh(), {signal});
    globalThis.navigation?.addEventListener('currententrychange', () => veil?.refresh(), {signal});
    veil?.refresh();
    schedule();

    function approach(event) {
        if (!event.isTrusted || event.pointerType !== 'mouse' || event.buttons || candidate || pending) return;
        const layer = event.target;
        if (!(layer instanceof HTMLAnchorElement) || layer.firstChild) return;
        if (restore && exposed !== layer) return;
        const control = underneath(layer, event.clientX, event.clientY);
        if (!control || !safe(control)) return;
        if (exposed === layer) clear();
        if (eligible(layer) && opening(layer, control)) preview(layer, [control]);
    }
    addEventListener('pointermove', approach, {capture: true, passive: true, signal});
    for (const type of ['scroll', 'resize']) {
        addEventListener(type, () => {
            if (pending || exposed) changed();
        }, {capture: true, passive: true, signal});
    }
    // Chromium can blur the opener before Qt reports the denial. Keep the
    // short-lived click candidate until that reply, never an open hole.
    addEventListener('blur', () => {
        if (pending || exposed) clear();
    }, {signal});
    addEventListener('focus', () => schedule(), {signal});
    document.addEventListener('visibilitychange', () => document.hidden ? clear() : schedule(), {signal});

    let surface, serial = 0;
    let anchor;
    function identify(event) {
        if (!event.isTrusted) return;
        const el = event.composedPath()[0];
        pending = null;
        anchor = null;
        input.following = false;
        candidate = null;
        if (!el?.closest || el.closest('input,textarea,select,[contenteditable=true]')) return;
        const layer = event.type === 'pointerdown' && trap(el, event.clientX, event.clientY)?.layer;
        if (layer) {
            clear();
            candidate = {layer, x: event.clientX, y: event.clientY, href: layer.href};
            expiry = setTimeout(clear, 10000);
            intent.link(':trap');
            return;
        }
        const link = el.closest('a[href],area[href]');
        const hint = controlHint(el);
        if (hint) intent.link(hint);
        // Keep only an opaque per-document ID for consecutive background
        // clicks. A role, keyboard target, link or form is never background.
        if (!link && !hint && event.type === 'pointerdown' && el.matches('html,body,main,section,div') &&
            !el.closest('a,button,form,dialog,label,summary,[tabindex],[role],[contenteditable],[onclick],[aria-label]')) {
            if (surface?.deref() !== el) {
                surface = new WeakRef(el);
                ++serial;
            }
            intent.link(':surface:' + serial);
        } else surface = null;
        if (link?.hasAttribute('download')) return;
        if (link && /^https?:$/.test(link.protocol) && link.href.split('#')[0] !== location.href.split('#')[0]) {
            anchor = link;
            intent.link(link.hostname);
        }
    }

    addEventListener('pointerdown', identify, {capture: true, passive: true, signal});
    addEventListener('click', event => {
        if (event.isTrusted && restore) changed();
    }, {capture: true, passive: true, signal});
    addEventListener('click', event => {
        if (!event.isTrusted) return;
        if (!event.detail) identify(event); // keyboard activation has no pointerdown
        // The handler can cancel a fallback link and substitute an OAuth window.
        // Only signal normal dispatch after the target's handler has run.
        if (anchor && !event.defaultPrevented && event.composedPath().includes(anchor)) {
            input.following = true;
            intent.link(':proceed');
        }
        anchor = null;
    }, {passive: true, signal});
});
