document.addEventListener('DOMContentLoaded', () => {
  const errorSummary = document.querySelector('[data-error-summary]');
  if (errorSummary) errorSummary.focus();
  const query = document.getElementById('directory-query');
  if (query && query.value) query.setSelectionRange(query.value.length, query.value.length);
  // Destructive forms carry their own question in data-confirm.
  document.querySelectorAll('form[data-confirm]').forEach(form => {
    form.addEventListener('submit', event => {
      if (!confirm(form.dataset.confirm)) event.preventDefault();
    });
  });
});

// Company page: sheet tabs and contact copy-as-TSV.
document.addEventListener('DOMContentLoaded', () => {
  const book = document.getElementById('workbook');
  if (!book) return;
  const tabs = [...book.querySelectorAll('.sheet-tab')];
  const panels = [...book.querySelectorAll('.sheet-panel')];
  const contactsCopy = document.getElementById('contacts-copy');
  const contactsTable = document.getElementById('contact-cards');
  // A cell's visible value: screen-reader text, the empty-value dash and buttons are left out.
  const cellText = cell => {
    const main = cell.cloneNode(true);
    main.querySelectorAll('.sr-only, .value-empty, button, summary').forEach(x => x.remove());
    return main.textContent.replace(/\s+/g, ' ').trim();
  };
  book.classList.add('is-tabbed');
  // Grid header rows pin just below whatever stays pinned above them: the top bar, and the sheet tabs
  // where they are sticky (not on phones).
  const tabStrip = book.querySelector('.sheet-tabs');
  const setTop = () => {
    const bar = document.querySelector('.topbar');
    let top = bar && getComputedStyle(bar).position === 'sticky' ? bar.offsetHeight : 0;
    if (getComputedStyle(tabStrip).position === 'sticky') top += tabStrip.offsetHeight;
    book.style.setProperty('--xl-top', top + 'px');
  };
  setTop();
  window.addEventListener('resize', setTop);
  // Wide sheets scroll sideways inside their frame; mark available directions for visual cues.
  const scrollFrames = [...book.querySelectorAll('.xl-table-frame')];
  const syncScrollFrame = frame => {
    const scroller = frame.querySelector('.xl-scroll');
    if (!scroller) return;
    const max = scroller.scrollWidth - scroller.clientWidth;
    const scrollable = max > 1;
    frame.classList.toggle('is-scrollable', scrollable);
    frame.classList.toggle('can-scroll-left', scrollable && scroller.scrollLeft > 1);
    frame.classList.toggle('can-scroll-right', scrollable && scroller.scrollLeft < max - 1);
  };
  const syncScrollFrames = () => scrollFrames.forEach(frame => {
    if (frame.offsetParent !== null) syncScrollFrame(frame);
  });
  scrollFrames.forEach(frame => {
    const scroller = frame.querySelector('.xl-scroll');
    if (scroller) scroller.addEventListener('scroll', () => syncScrollFrame(frame), {passive:true});
  });
  window.addEventListener('resize', syncScrollFrames);
  let active = [];

  const select = (tab, focus) => {
    tabs.forEach(t => {
      const on = t === tab;
      t.setAttribute('aria-selected', on);
      t.tabIndex = on ? 0 : -1;
    });
    active = panels.filter(p => p.id === tab.getAttribute('aria-controls'));
    panels.forEach(p => { p.hidden = !active.includes(p); });
    // Keep the selected tab in view when the tab strip scrolls sideways (phones).
    const strip = tab.parentNode;
    if (tab.offsetLeft < strip.scrollLeft || tab.offsetLeft + tab.offsetWidth > strip.scrollLeft + strip.clientWidth) strip.scrollLeft = tab.offsetLeft - 8;
    syncScrollFrames();
    if (focus) tab.focus();
  };

  tabs.forEach(tab => tab.addEventListener('click', event => {
    event.preventDefault();
    select(tab);
    history.replaceState(null, '', tab.getAttribute('href'));
  }));
  // Arrow keys move between tabs, as in a standard tab list.
  book.querySelector('.sheet-tabs').addEventListener('keydown', event => {
    const i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    const next = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    select(tab, true);
    history.replaceState(null, '', tab.getAttribute('href'));
  });

  // Copy what is shown as tab-separated text, which pastes into Excel as cells; a blank line separates tables.
  const tableLines = table => [...table.tBodies[0].rows].filter(r => !r.hidden && !r.classList.contains('xl-group'))
    .map(r => [...r.querySelectorAll(':scope > [data-cell]')].filter(c => !c.hidden).map(cellText).join('\t'));
  const copyText = (button, text) => navigator.clipboard.writeText(text).then(() => {
    const label = button.querySelector('span');
    label.textContent = 'Copied';
    button.classList.add('copied');
    setTimeout(() => { label.textContent = 'Copy'; button.classList.remove('copied'); }, 1400);
  });
  // The contacts table on its own: header row plus one line per contact shown.
  if (contactsCopy) contactsCopy.addEventListener('click', () => {
    if (!navigator.clipboard) return;
    const lines = tableLines(contactsTable);
    if (lines.length > 1) copyText(contactsCopy, lines.join('\n'));
  });

  // Open the sheet named in the URL (#sec-contact), or the one holding the element it names
  // (#sec-contacts), else the first one.
  const fromHash = () => {
    if (location.hash.length < 2) return null;
    const target = document.getElementById(decodeURIComponent(location.hash.slice(1)));
    return tabs.find(t => t.getAttribute('href') === location.hash)
      || (target && tabs.find(t => document.getElementById(t.getAttribute('aria-controls'))?.contains(target)));
  };
  select(fromHash() || tabs[0]);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(syncScrollFrames);
  window.addEventListener('hashchange', () => { const t = fromHash(); if (t) select(t); });
});

// Account menu (header): close on outside click or Escape.
document.addEventListener('DOMContentLoaded', () => {
  const account = document.querySelector('.account');
  if (!account) return;
  document.addEventListener('click', event => { if (!account.contains(event.target)) account.open = false; });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && account.open) { account.open = false; account.querySelector('summary').focus(); }
  });
});

// Slow forms (imports): show a working state on the pressed button. The button is not disabled,
// so its name/value is still submitted.
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('form[data-busy]').forEach(form => {
    form.addEventListener('submit', event => {
      const button = event.submitter || form.querySelector('button');
      if (!button) return;
      button.classList.add('is-busy');
      button.setAttribute('aria-busy', 'true');
      button.textContent = form.dataset.busy;
    });
  });
});

// Copy buttons (data-copy): copy the value and confirm on the button itself.
document.addEventListener('click', event => {
  const button = event.target.closest('[data-copy]');
  if (!button || !navigator.clipboard) return;
  event.preventDefault();
  navigator.clipboard.writeText(button.dataset.copy).then(() => {
    button.classList.add('copied');
    button.setAttribute('aria-label', 'Copied');
    setTimeout(() => button.classList.remove('copied'), 1400);
  });
});

// Company Name Entity copy: text feedback plus a fallback for non-HTTPS pages.
document.addEventListener('click', event => {
  const button = event.target.closest('.name-copy');
  if (!button) return;
  event.preventDefault();
  const text = button.dataset.copyName || '';
  const fallback = () => {
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.top = '-1000px';
    document.body.appendChild(area);
    try {
      area.select();
      return document.execCommand('copy');
    } catch (error) {
      return false;
    } finally {
      area.remove();
    }
  };
  const done = () => {
    button.textContent = 'Copied!';
    button.classList.add('copied');
    clearTimeout(button._copyTimer);
    button._copyTimer = setTimeout(() => {
      button.textContent = 'Copy';
      button.classList.remove('copied');
    }, 1500);
  };
  if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(done).catch(() => { if (fallback()) done(); });
  } else if (fallback()) {
    done();
  }
});

// Recently viewed agents: kept in this browser only, per signed-in user, and cleared on sign-out.
// Opening a link still goes through the server's access check.
(() => {
  const user = document.body.dataset.user;
  if (!user) return;
  const key = 'recent-agents:' + user;
  const read = () => { try { return JSON.parse(localStorage.getItem(key)) || []; } catch (e) { return []; } };
  const write = list => { try { localStorage.setItem(key, JSON.stringify(list)); } catch (e) { /* storage unavailable */ } };
  const current = document.getElementById('recent-item');
  if (current) {
    try {
      const item = JSON.parse(current.textContent);
      write([item, ...read().filter(x => x.id !== item.id)].slice(0, 8));
    } catch (e) { /* malformed item: skip */ }
  }
  const list = document.getElementById('recent-list');
  if (list) {
    const items = read();
    items.forEach(item => {
      const li = document.createElement('li');
      const a = document.createElement('a');
      a.href = '/company/' + encodeURIComponent(item.id);
      const name = document.createElement('span'); name.className = 'recent-name'; name.textContent = item.name;
      const meta = document.createElement('span'); meta.className = 'recent-meta';
      meta.textContent = [item.agent, item.place, item.country].filter(Boolean).join(' · ');
      a.append(name, meta); li.append(a); list.append(li);
    });
    list.hidden = items.length === 0;
    document.getElementById('recent-empty').hidden = items.length > 0;
  }
  document.querySelectorAll('form[data-signout]').forEach(form => form.addEventListener('submit', () => {
    try { localStorage.removeItem(key); } catch (e) { /* storage unavailable */ }
  }));
})();

// Renewal lists remain available when JavaScript is disabled.
document.addEventListener('DOMContentLoaded', () => {
  const controls = document.querySelector('[data-renewal-switch]');
  if (!controls) return;
  const lists = document.querySelectorAll('[data-renewal-list]');
  const buttons = controls.querySelectorAll('[data-renewal-select]');
  const select = key => {
    lists.forEach(list => { list.hidden = list.dataset.renewalList !== key; });
    buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.renewalSelect === key)));
  };
  buttons.forEach(button => button.addEventListener('click', () => select(button.dataset.renewalSelect)));
  select('soon');
  controls.hidden = false;
});

// Admin account actions: progressive disclosure only; the server still verifies every sensitive save.
document.addEventListener('DOMContentLoaded', () => {
  const resetPanel = document.querySelector('[data-mfa-reset-panel]');
  const resetDialog = document.querySelector('[data-mfa-reset-dialog]');
  if (resetPanel && resetDialog && typeof resetDialog.showModal === 'function') {
    const resetForm = resetPanel.querySelector('[data-mfa-reset-form]');
    const trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'danger';
    trigger.textContent = resetPanel.querySelector('summary').textContent;
    trigger.setAttribute('aria-haspopup', 'dialog');
    resetPanel.before(trigger);
    resetDialog.append(resetForm);
    resetPanel.hidden = true;
    resetForm.querySelector('[data-mfa-reset-fallback-cancel]').hidden = true;
    const cancel = resetForm.querySelector('[data-mfa-reset-cancel]');
    cancel.hidden = false;
    trigger.addEventListener('click', () => { resetDialog.showModal(); cancel.focus(); });
    cancel.addEventListener('click', () => resetDialog.close());
    resetDialog.addEventListener('close', () => trigger.focus());
  }
  const setVerification = (form, active) => {
    const panel = form.querySelector('[data-admin-verification]');
    panel.hidden = !active;
    panel.disabled = !active;
    panel.querySelectorAll('[data-verification-required]').forEach(input => {
      input.required = active;
      if (!active) input.value = '';
    });
    if (!active) {
      const method = panel.querySelector('[name="method"]');
      if (method) method.value = 'totp';
    }
  };
  document.querySelectorAll('form[data-verification="account"], form[data-verification="policy"]').forEach(form => {
    const update = () => {
      const policy = form.dataset.verification === 'policy';
      const active = policy
        ? form.elements.required.value !== form.dataset.initialRequired
        : form.elements.password.value !== '' || form.elements.role.value !== form.dataset.initialRole || form.elements.status.value !== form.dataset.initialStatus;
      setVerification(form, active);
      if (policy) form.querySelector('button[type="submit"]').disabled = !active;
    };
    form.addEventListener('input', update);
    form.addEventListener('change', update);
    form.addEventListener('submit', update);
    form.addEventListener('reset', () => setTimeout(update, 0));
    window.addEventListener('pageshow', update);
    update();
  });
  const deleteForm = document.querySelector('form[data-verification="delete"]');
  const workbookForm = document.querySelector('form[data-verification="workbook"]');
  if (workbookForm) {
    const initial = JSON.parse(workbookForm.dataset.initialCountries).map(String).sort();
    const update = () => {
      const enabled = workbookForm.elements.submit_workbooks.checked;
      workbookForm.querySelector('.workbook-country-options').disabled = !enabled;
      const selected = enabled ? [...workbookForm.querySelectorAll('[name="upload_countries"]:checked')].map(input => input.value).sort() : [];
      const changed = JSON.stringify(initial) !== JSON.stringify(selected) || enabled !== (initial.length > 0);
      setVerification(workbookForm, changed);
      workbookForm.querySelector('button[type="submit"]').disabled = !changed;
    };
    workbookForm.addEventListener('change', update);
    workbookForm.addEventListener('submit', update);
    window.addEventListener('pageshow', update);
    update();
  }
  if (deleteForm) {
    const open = document.querySelector('[data-delete-open]');
    const cancel = deleteForm.querySelector('[data-delete-cancel]');
    const show = active => {
      deleteForm.hidden = !active;
      setVerification(deleteForm, active);
      open.hidden = active;
      open.setAttribute('aria-expanded', String(active));
      if (active) deleteForm.querySelector('[name="current_password"]').focus();
    };
    cancel.hidden = false;
    open.addEventListener('click', () => show(true));
    cancel.addEventListener('click', () => { show(false); open.focus(); });
    show(false);
  }
});
