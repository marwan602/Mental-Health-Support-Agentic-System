import { api, formatDate } from './api.js';

const colors = ['leaf', 'sand', 'violet', 'peach', 'rose', 'aqua'];

export function createWorkspace(ui) {
  const { head, link, icon, escapeText: e, go, render, announce, getUser, onSignedOut } = ui;
  let categories = null;
  let activeCategory = null;
  let journalEntries = null;
  let profileData = null;
  let crisisData = null;
  let loadingKey = null;

  const badge = value => `<span class="badge">${e(value)}</span>`;
  const section = (name, content, extra = '') => `<section class="surface stack ${extra}"><h2>${name}</h2>${content}</section>`;
  const input = (label, name, value = '', type = 'text', attrs = '') =>
    `<label class="field"><span>${label}</span><input name="${name}" type="${type}" value="${e(value ?? '')}" ${attrs}></label>`;
  const textarea = (label, name, value = '', attrs = '') =>
    `<label class="field"><span>${label}</span><textarea name="${name}" ${attrs}>${e(value ?? '')}</textarea></label>`;
  const submit = (value, extra = '') => `<button type="submit" class="button ${extra}">${value}</button>`;

  async function ensureLoaded(key, fn) {
    if (loadingKey === key) return;
    loadingKey = key;
    try {
      await fn();
    } catch (err) {
      announce(err.message);
    } finally {
      if (loadingKey === key) loadingKey = null;
      render();
    }
  }

  function activitiesPage() {
    if (!getUser()) return head('Activities', 'Sign in to explore guided activities.') + link('Sign in', 'signin');
    if (!categories) {
      ensureLoaded('activities', async () => { categories = (await api('/api/activities')).categories || []; });
      return head('Activities', 'Loading activities…');
    }
    return head('Activities', 'Find support for what you need today. Choose a category to explore exercises.') +
      `<div class="workspace-heading"><h2>Explore by category</h2>${link('Open journal', 'journal', true)}</div>
      <div class="activity-grid">${categories.map((c, idx) =>
        `<button type="button" class="activity-tile ${colors[idx % colors.length]}" data-work="activity" data-id="${e(c.key)}">
          <span class="activity-icon">${icon(c.key === 'cbt' ? 'plan' : c.key === 'relationships' ? 'chat' : c.key === 'emotions' ? 'heart' : 'activities')}</span>
          <strong>${e(c.title)}</strong><span>${e(c.description || c.subtitle || '')}</span>
          <span class="tile-open">Explore activities <span aria-hidden="true">›</span></span>
        </button>`).join('')}</div>`;
  }

  function activityPage() {
    if (!getUser()) return head('Activity', 'Sign in to continue.') + link('Sign in', 'signin');
    const key = new URLSearchParams(location.hash.split('?')[1] ?? '').get('key') || activeCategory?.key;
    if (!key) return activitiesPage();
    if (!activeCategory || activeCategory.key !== key) {
      ensureLoaded('activity:' + key, async () => { activeCategory = await api(`/api/activities/${encodeURIComponent(key)}`); });
      return head('Activities', 'Loading exercises…');
    }
    const items = activeCategory.items || [];
    return head(e(activeCategory.title || 'Activities'), e(activeCategory.description || '')) +
      `<div class="stack">${items.map(item =>
        section(e(item.title),
          `<p>${e(item.summary || '')}</p>
          ${Array.isArray(item.steps) ? `<ol class="exercise-steps">${item.steps.map(s => `<li>${e(s)}</li>`).join('')}</ol>` : ''}
          <div class="button-row">
            ${item.completed ? badge('Completed') : `<button type="button" class="button" data-work="complete-activity" data-id="${e(item.id)}">Mark complete</button>`}
          </div>`)).join('')}
      <div>${link('Back to Activities', 'activities', true)}</div></div>`;
  }

  function journalPage() {
    if (!getUser()) return head('Journal', 'Sign in to view your journal.') + link('Sign in', 'signin');
    if (!journalEntries) {
      ensureLoaded('journal', async () => { journalEntries = (await api('/api/journal')).entries || []; });
      return head('Journal', 'Loading entries…');
    }
    const cards = journalEntries.length
      ? journalEntries.map((item, idx) =>
          `<article class="surface journal-card ${idx === 0 ? 'journal-feature' : ''}">
            <p class="entry-date">${formatDate(item.created_at)}</p>
            <h3>${e(item.title || 'Untitled entry')}</h3>
            <p class="entry-preview">${e(item.body)}</p>
            ${item.tag ? badge(item.tag) : ''}
            <button type="button" class="button secondary" data-work="delete-entry" data-id="${e(item.id)}">Delete</button>
          </article>`).join('')
      : '<p>No entries yet. Write your first entry below.</p>';
    return head('Journal', 'A private space saved to your account.') +
      `<div class="workspace-grid">
        <div class="stack">
          ${section('Write an entry',
            `<form class="stack" data-work-form="journal">
              ${input('Title', 'title', '', 'text', 'maxlength="120" placeholder="Optional title"')}
              ${textarea('Entry', 'body', '', 'required maxlength="8000" placeholder="What’s on your mind?"')}
              ${input('Tag', 'tag', '', 'text', 'maxlength="40" placeholder="Optional tag"')}
              <p data-work-error role="alert" hidden></p>
              ${submit('Save entry')}
            </form>`)}
        </div>
        <div class="stack"><h2>Previous entries</h2><div class="journal-grid">${cards}</div></div>
      </div>`;
  }

  function profilePage() {
    const user = getUser();
    if (!user) return head('Profile', 'Sign in to manage your account.') + link('Sign in', 'signin');
    if (!profileData) {
      ensureLoaded('profile', async () => { profileData = await api('/api/profile'); });
      return head('Profile', 'Loading your profile…');
    }
    const tc = profileData.trusted_contact;
    return head('Profile', `${e(user.name)} · ${e(user.email)}`) +
      `<div class="workspace-grid">
        <div class="stack">
          ${section('Account',
            `<p><strong>Role:</strong> ${e(user.role)}${user.age ? ` · <strong>Age:</strong> ${user.age}` : ''}</p>
            <div class="button-row">
              ${user.role === 'patient' ? '<button type="button" class="button secondary" data-work="export">Export my data (JSON)</button>' : ''}
              <button type="button" class="button secondary" data-journey="signout">Sign out</button>
            </div>`)}
          ${user.role === 'patient' ? section('Trusted contact',
            `<form class="stack" data-work-form="contact">
              ${input('Name', 'name', tc?.name || '', 'text', 'required maxlength="100"')}
              ${input('Phone', 'phone', tc?.phone || '', 'tel', 'maxlength="30"')}
              ${input('Note', 'note', tc?.note || '', 'text', 'maxlength="200"')}
              <p data-work-error role="alert" hidden></p>
              <div class="button-row">${submit('Save contact')}${tc ? '<button type="button" class="button secondary" data-work="clear-contact">Remove</button>' : ''}</div>
            </form>`) : ''}
        </div>
        <div class="stack">
          ${user.role === 'patient' ? section('Delete account',
            `<p>Permanently removes your account and all saved clinical records.</p>
            <form class="stack" data-work-form="delete-account">
              ${input('Confirm password', 'password', '', 'password', 'required')}
              <p data-work-error role="alert" hidden></p>
              ${submit('Delete my account', 'secondary')}
            </form>`) : ''}
        </div>
      </div>`;
  }

  function crisisPage() {
    if (!crisisData) {
      ensureLoaded('crisis', async () => { crisisData = await api('/api/crisis'); });
      return head('Crisis Help', 'Loading support numbers…');
    }
    const em = crisisData.emergency || {};
    const hl = crisisData.hotline || {};
    const tc = crisisData.trusted_contact;
    return head('Crisis Help', 'If you are in immediate danger, please reach out to emergency services or someone you trust.') +
      `<div class="workspace-grid">
        ${section('Emergency contacts',
          `<p><strong>${e(em.label || 'Emergency')}:</strong> ${e(em.number || '123')}</p>
          <p><strong>${e(hl.label || 'Mental-health hotline')}:</strong> ${e(hl.number || '16328')}</p>`) }
        ${tc ? section('Your trusted contact', `<p><strong>${e(tc.name)}</strong>${tc.phone ? ` · ${e(tc.phone)}` : ''}</p>${tc.note ? `<p>${e(tc.note)}</p>` : ''}`) : ''}
      </div>`;
  }

  function attach() {
    document.addEventListener('click', async event => {
      const btn = event.target.closest('[data-work]');
      if (!btn) return;
      const kind = btn.dataset.work;
      if (kind === 'activity') {
        activeCategory = null;
        go('activity?key=' + encodeURIComponent(btn.dataset.id));
      } else if (kind === 'complete-activity') {
        btn.disabled = true;
        try {
          await api(`/api/activities/${encodeURIComponent(btn.dataset.id)}/complete`, { method: 'POST' });
          if (activeCategory) activeCategory = await api(`/api/activities/${encodeURIComponent(activeCategory.key)}`);
          announce('Activity marked complete.');
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'delete-entry') {
        btn.disabled = true;
        try {
          await api(`/api/journal/${encodeURIComponent(btn.dataset.id)}`, { method: 'DELETE' });
          journalEntries = (await api('/api/journal')).entries || [];
          announce('Journal entry deleted.');
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'clear-contact') {
        btn.disabled = true;
        try {
          await api('/api/trusted-contact', { method: 'DELETE' });
          profileData = await api('/api/profile');
          crisisData = null;
          announce('Trusted contact removed.');
          render();
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      } else if (kind === 'export') {
        btn.disabled = true;
        try {
          const data = await api('/api/me/export', { method: 'POST' });
          const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = 'haven-export.json';
          a.click();
          URL.revokeObjectURL(a.href);
        } catch (err) {
          announce(err.message);
        } finally {
          btn.disabled = false;
        }
      }
    });

    document.addEventListener('submit', async event => {
      const form = event.target;
      const kind = form.dataset.workForm;
      if (!kind) return;
      event.preventDefault();
      const fd = new FormData(form);
      const val = k => String(fd.get(k) ?? '').trim();
      const errBox = form.querySelector('[data-work-error]');
      if (errBox) errBox.hidden = true;
      const btn = event.submitter;
      if (btn) btn.disabled = true;
      try {
        if (kind === 'journal') {
          await api('/api/journal', { method: 'POST', body: { title: val('title'), body: val('body'), tag: val('tag') || null } });
          journalEntries = (await api('/api/journal')).entries || [];
          form.reset();
          announce('Journal entry saved.');
          render();
        } else if (kind === 'contact') {
          await api('/api/trusted-contact', { method: 'PUT', body: { name: val('name'), phone: val('phone'), note: val('note') } });
          profileData = await api('/api/profile');
          crisisData = null;
          announce('Trusted contact saved.');
          render();
        } else if (kind === 'delete-account') {
          await api('/api/me/delete', { method: 'POST', body: { password: val('password') } });
          onSignedOut();
        }
      } catch (err) {
        if (errBox) { errBox.textContent = err.message; errBox.hidden = false; }
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  }

  return {
    attach,
    renderMessage: '<p id="workspace-message" class="note" tabindex="-1" hidden></p>',
    reset() { categories = null; activeCategory = null; journalEntries = null; profileData = null; crisisData = null; },
    pages: {
      activities: activitiesPage,
      activity: activityPage,
      journal: journalPage,
      profile: profilePage,
      'clinician-profile': profilePage,
      crisis: crisisPage,
    },
  };
}
