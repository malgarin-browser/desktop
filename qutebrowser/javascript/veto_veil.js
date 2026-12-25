// SPDX-License-Identifier: GPL-3.0-or-later

// Instinct's isolated world. Only ask for the local policy after recognizing a
// reminder. No page text, element identifiers or user input leave the renderer.
function createVeil(intent, signal) {
    const modal = 'dialog,[popover],[role=dialog],[role=alertdialog],[aria-modal=true]';
    const protectedArea = 'form,dialog,[popover],[inert],[contenteditable],[aria-hidden=true],[aria-disabled=true]';
    const visibility = {opacityProperty:true, visibilityProperty:true};
    // A page that explicitly reshowed its own dialog gets the last word.
    const overridden = new WeakSet();
    let enabled = false, frame, pending, active;

    function visible(el) {
        if (!el.checkVisibility(visibility)) return false;
        const css = getComputedStyle(el);
        return Number(css.opacity) >= 0.5 && css.filter === 'none' && css.clipPath === 'none' &&
            css.color !== 'rgba(0, 0, 0, 0)' && parseFloat(css.fontSize) >= 10;
    }

    function readable(main) {
        if (!main || main.closest(protectedArea + ',' + modal) || !visible(main)) return false;
        const walk = document.createNodeIterator(main, NodeFilter.SHOW_ALL);
        for (let left = 96, node; left && (node = walk.nextNode()); --left) {
            if (node.nodeType !== Node.TEXT_NODE || node.length < 16) continue;
            const parent = node.parentElement;
            if (parent.closest(protectedArea + ',' + modal + ',nav,button,script,style') || !visible(parent)) continue;
            // Bound both the copy and the layout range even for one huge text node.
            const text = node.substringData(0, 128);
            if (text.trim().length < 16) continue;
            const range = document.createRange();
            range.setStart(node, 0);
            range.setEnd(node, text.length);
            const box = range.getBoundingClientRect();
            if (box.width > 0 && box.height > 0 && box.bottom > 0 && box.right > 0 &&
                box.top < innerHeight && box.left < innerWidth) return true;
        }
        return false;
    }

    // Accept complete, short messages, not a keyword somewhere in a dialog.
    // Extra conditions (including access, payment or consent) fail closed.
    function optional(copy) {
        const text = copy.toLowerCase().replace(/’/g, "'").replace(/[.!?\s]+/g, ' ').trim()
            .replace(/\bad[ -]?block(?:er|ing)?\b/g, 'adblock');
        const request = text.replace(/^(?:adblock (?:detected|enabled)|we(?:'ve| have)? detected (?:an |your )?adblock|(?:we noticed (?:that )?|it looks like )?you(?:'re| are) using an adblock)(?: |$)/, '');
        return text && (!request || /^(?:please )?(?:disable|turn off|pause) (?:your |the )?adblock(?: to support (?:us|our work|our site|this site))?$/.test(request));
    }

    function reminder(layer) {
        const walk = document.createNodeIterator(layer, NodeFilter.SHOW_ALL);
        let button, copy = '', remaining = 512;
        for (let left = 64, node; (node = walk.nextNode()); --left) {
            if (!left) return false;
            if (node.nodeType === Node.ELEMENT_NODE) {
                // No links, forms, editable fields, custom controls or embedded content.
                if (!node.matches('div,section,h1,h2,h3,h4,p,span,b,strong,i,em,br,button') ||
                    node.matches(protectedArea + ',[aria-label],[aria-describedby],[aria-labelledby]') ||
                    (node !== layer && node.hasAttribute('role'))) return false;
                if (node instanceof HTMLButtonElement) {
                    if (button || node.form || node.matches(':disabled,[form],[popovertarget],[commandfor]')) return false;
                    button = node;
                }
            } else if (node.nodeType === Node.TEXT_NODE) {
                remaining -= node.length;
                if (remaining < 0) return false;
                if (node.data.trim() && !visible(node.parentElement)) return false;
                if (!button?.contains(node)) copy += ' ' + node.data;
            }
        }
        if (!button || !optional(copy) || !visible(button) ||
            !/^(?:not now|continue without disabling|maybe later|no thanks|dismiss|close)$/i.test(button.innerText.trim())) return false;
        const box = button.getBoundingClientRect();
        return box.width >= 12 && box.height >= 12 && box.left >= 0 && box.top >= 0 &&
            box.right <= innerWidth && box.bottom <= innerHeight &&
            button.contains(document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2));
    }

    function find() {
        // One hit test, not a page-wide search for text or newly mounted dialogs.
        const hit = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
        const layer = hit?.closest('[role=dialog][aria-modal=true]');
        if (!layer || overridden.has(layer) || layer.closest(protectedArea) || layer.parentElement?.closest(modal) ||
            getComputedStyle(layer).position !== 'fixed' || !visible(layer)) return;
        const box = layer.getBoundingClientRect();
        if (box.left > 1 || box.top > 1 || box.right < document.documentElement.clientWidth - 1 ||
            box.bottom < document.documentElement.clientHeight - 1 || !reminder(layer)) return;
        const main = document.querySelector('main,[role=main],article');
        if (readable(main) && document.querySelectorAll(modal).length === 1) return {layer, main};
    }

    function releaseLock() {
        // Never override a stylesheet, a fixed body or a per-axis setting.
        const roots = [document.body, document.documentElement].filter(el => el.style.overflow === 'hidden');
        if (roots.length !== 1) return;
        const root = roots[0], style = root.style;
        if (style.getPropertyPriority('overflow') || getComputedStyle(root).position === 'fixed') return;
        // Leave a distinguishable value: the site's own unlock normally removes
        // the property, in which case undo must not lock the page again.
        style.overflow = 'visible';
        return () => {
            if (style.overflow === 'visible' && !style.getPropertyPriority('overflow')) style.overflow = 'hidden';
        };
    }

    function restore() {
        if (!active) return;
        edits.disconnect();
        const {layer, display, priority, hadStyle, lock} = active;
        active = null;
        const style = layer.style;
        if (style.display === 'none' && style.getPropertyPriority('display') === 'important') {
            style.setProperty('display', display, priority);
            if (!hadStyle && layer.getAttribute('style') === '') layer.removeAttribute('style');
        } else overridden.add(layer);
        lock?.();
    }

    // The shared observer handles discovery and removal. Only a suppressed
    // reminder needs full attribute and character-data coverage for recycling.
    const edits = new MutationObserver(() => {
        restore();
        schedule();
    });

    function inspect() {
        frame = null;
        if (signal.aborted) return;
        if (active) {
            // When another modal arrives, relinquish both changes. Once it
            // leaves, discovery can qualify the original reminder afresh.
            if (!visible(active.main) || active.main.closest(protectedArea + ',' + modal) ||
                active.layer.closest(protectedArea) || active.layer.parentElement.closest(modal) ||
                document.querySelectorAll(modal).length !== 1) restore();
            return;
        }
        const candidate = find();
        if (!candidate) return;
        const url = location.href;
        pending = candidate;
        intent.noticePolicy(reply => {
            if (pending !== candidate) return;
            pending = null;
            if (!reply || signal.aborted) return;
            if (location.href !== url) return schedule();
            const current = find();
            if (!current) return;
            const {layer, main} = current;
            if (layer !== candidate.layer) return schedule();
            try {
                if (JSON.parse(reply).some(selector => layer.matches(selector))) return;
            } catch (error) {
                if (error.name === 'SyntaxError') return; // Unsupported selector: leave the notice alone.
                throw error;
            }
            const hadStyle = layer.hasAttribute('style');
            const style = layer.style, display = style.display, priority = style.getPropertyPriority('display');
            style.setProperty('display', 'none', 'important');
            active = {layer, main, url, parent:layer.parentElement, display, priority, hadStyle, lock:releaseLock()};
            edits.observe(layer, {subtree:true, childList:true, attributes:true, characterData:true});
        });
    }

    function schedule() {
        if (enabled && !signal.aborted && frame == null && !pending) frame = requestAnimationFrame(inspect);
    }

    function mutations(records) {
        if (!enabled || pending) return;
        if (active) {
            const {layer, main, url, parent} = active;
            if (!layer.isConnected || layer.parentElement !== parent || !main.isConnected || url !== location.href) {
                restore();
                return schedule();
            }
        }
        if (frame != null) return;
        if (records.length > 32) return schedule();
        for (const record of records) {
            const target = record.target;
            if (active && active.layer.contains(target)) continue;
            if (record.type === 'childList') {
                if (record.addedNodes.length > 32 || (!active && target.closest(modal))) return schedule();
                for (const node of record.addedNodes) {
                    if (node.nodeType === 1 && (node.matches(modal) || (node.firstElementChild && node.querySelector(modal))))
                        return schedule();
                }
            } else if (record.attributeName === 'role' || record.attributeName === 'aria-modal' ||
                       record.attributeName === 'open' || record.attributeName === 'popover' ||
                       target.closest(modal) || (active && (target.contains(active.main) ||
                       target.contains(active.layer)))) return schedule();
        }
    }

    function reset() {
        enabled = false;
        cancelAnimationFrame(frame);
        frame = pending = null;
        restore();
    }

    function refresh() {
        reset();
        enabled = true;
        schedule();
    }

    return {mutations, reset, refresh};
}
