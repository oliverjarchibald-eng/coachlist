const byId = (id) => document.getElementById(id);
const desk = byId('desk');
const picker = byId('trip-picker');
const dialog = byId('modal');
const form = byId('modal-form');
const pounds = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP' });
const londonDate = new Intl.DateTimeFormat('en-GB', {
  weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/London',
});
const money = (pence) => pounds.format(pence / 100);
const date = (value) => londonDate.format(new Date(value));
const esc = (value) => String(value).replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const statusLabels = {
  held: 'Held', confirmed: 'Confirmed', waitlisted: 'Waiting', expired: 'Expired', cancelled: 'Cancelled',
};
const eventLabels = {
  trip_created: 'Trip created', booking_held: 'Seats held', waitlisted: 'Joined waitlist', promoted: 'Offered seats',
  expired: 'Hold expired', cancelled: 'Booking cancelled', confirmed: 'Booking confirmed', checked_in: 'Boarded',
  payment_recorded: 'Payment logged', refund_recorded: 'Refund logged',
};
const tabs = { bookings: 'Bookings', waitlist: 'Waitlist', closed: 'Closed' };
const state = { trips: [], snapshot: null, selected: null, tab: 'bookings', search: '', demo: false };
let requestSequence = 0;
let refreshTimer;
let toastTimer;
let dialogAction;

async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    method: options.method || 'GET',
    ...(options.data === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options.data),
    }),
  });
  const payload = await response.json();
  if (!response.ok) {
    const message = Array.isArray(payload.detail) ? payload.detail.map((item) => item.msg).join(' ') : payload.detail;
    throw new Error(message || `Request failed (${response.status}).`);
  }
  return payload;
}

function toast(message) {
  clearTimeout(toastTimer);
  byId('toast').textContent = message;
  byId('toast').hidden = false;
  toastTimer = setTimeout(() => { byId('toast').hidden = true; }, 4500);
}

function pageError(message = '') {
  byId('page-error').textContent = message;
  byId('page-error').hidden = !message;
}

function updatePicker() {
  picker.replaceChildren(...state.trips.map((trip) => new Option(trip.title, trip.id)));
  if (state.trips.length === 0) picker.add(new Option('Your trips', ''));
  picker.value = state.selected ?? '';
  picker.disabled = state.trips.length === 0;
}

async function loadTrip(id, { refresh = false } = {}) {
  const request = ++requestSequence;
  clearTimeout(refreshTimer);
  if (!refresh) {
    state.selected = id;
    state.snapshot = null;
    state.tab = 'bookings';
    state.search = '';
    updatePicker();
    const url = new URL(location.href);
    url.searchParams.set('trip', id);
    history.replaceState(null, '', url);
    desk.setAttribute('aria-busy', 'true');
    desk.innerHTML = '<p class="loading">Loading trip…</p>';
  }
  try {
    const snapshot = await api(`/trips/${id}`);
    if (request !== requestSequence) return;
    const changed = JSON.stringify(snapshot) !== JSON.stringify(state.snapshot);
    state.snapshot = snapshot;
    pageError();
    if (changed) renderDesk();
    const upcoming = [snapshot.summary.next_expiry_at, !snapshot.summary.closed && snapshot.trip.booking_closes_at];
    const delays = upcoming.filter(Boolean).map((time) => new Date(time).getTime() - Date.now());
    const delay = Math.max(500, Math.min(30_000, ...delays));
    refreshTimer = setTimeout(() => loadTrip(id, { refresh: true }), delay);
  } catch (error) {
    if (request !== requestSequence) return;
    pageError(error.message);
    if (!refresh) desk.innerHTML = '<p class="loading">This trip could not be loaded.</p>';
    refreshTimer = setTimeout(() => loadTrip(id, { refresh: true }), 30_000);
  } finally {
    if (request === requestSequence) desk.setAttribute('aria-busy', 'false');
  }
}

function metric(label, value, detail, tone = '') {
  return `<div class="card metric ${tone}"><p class="metric-label">${label}</p><p class="metric-value">${value}</p><p class="metric-detail">${detail}</p></div>`;
}

function renderDesk() {
  if (!state.snapshot) {
    desk.setAttribute('aria-busy', 'false');
    desk.innerHTML = `<section class="empty"><div class="empty-mark" aria-hidden="true">↗</div><h1>Plan your first coach trip</h1><p>Set the route, capacity and fare to start taking bookings.</p><button class="button primary" type="button" data-action="new-trip">＋ Create trip</button></section>`;
    return;
  }
  const { trip, summary, activity } = state.snapshot;
  desk.innerHTML = `
    <section class="hero" aria-labelledby="trip-title">
      <div class="hero-copy"><div class="hero-labels"><span class="hero-label"><span aria-hidden="true"></span>${summary.closed ? 'Booking closed' : 'Booking open'}</span>${state.demo ? '<span class="demo-label">Demo data</span>' : ''}</div>
        <h1 id="trip-title">${esc(trip.title)}</h1>
        <dl class="trip-facts"><div><dt>Departure</dt><dd>${date(trip.departure_at)}</dd></div><div><dt>Booking closes</dt><dd>${date(trip.booking_closes_at)}</dd></div><div><dt>Return fare</dt><dd>${money(trip.fare_pence)} / seat</dd></div></dl>
      </div>
      <div class="route" aria-label="Route"><span class="route-caption">Coach route</span><div class="stop"><i aria-hidden="true"></i><strong>${esc(trip.origin)}</strong></div><div class="stop last"><i aria-hidden="true"></i><strong>${esc(trip.destination)}</strong></div></div>
    </section>
    <section class="metrics" aria-label="Trip totals">
      ${metric('Confirmed seats', `${summary.confirmed_seats}<span> / ${trip.capacity}</span>`, `${summary.checked_in_seats} checked in`, 'metric-green')}
      ${metric('Seats on hold', summary.held_seats, summary.next_expiry_at ? `Next expiry ${date(summary.next_expiry_at)}` : 'No active holds', 'metric-amber')}
      ${metric('Waiting list', summary.waitlisted_seats, `${summary.waitlisted_groups} ${summary.waitlisted_groups === 1 ? 'group' : 'groups'} waiting`, 'metric-blue')}
      ${metric('Net collected', money(summary.net_collected_pence), summary.refund_due_pence ? `${money(summary.refund_due_pence)} in refunds due` : `${money(summary.active_balance_pence)} outstanding`)}
    </section>
    <div class="desk-grid">
      <section class="card passenger-card" aria-labelledby="passenger-title">
        <div class="card-head"><div><h2 id="passenger-title">Passenger desk</h2><p>Manage reservations, payments and boarding.</p></div><button type="button" class="button primary" data-action="add" ${summary.closed ? 'disabled' : ''}>＋ Add booking</button></div>
        <div class="controls"><div class="tabs" role="group" aria-label="Passenger view">${Object.entries(tabs).map(([id, label]) => `<button type="button" data-tab="${id}" aria-pressed="${id === state.tab}">${label}</button>`).join('')}</div><label class="search"><span aria-hidden="true">⌕</span><span class="visually-hidden">Search passengers</span><input id="passenger-search" type="search" placeholder="Search passengers" value="${esc(state.search)}"></label></div>
        <div id="passenger-results"></div>
      </section>
      <aside class="side-desk" aria-label="Trip details and activity">
        <section class="card side-card"><h2>Seat allocation</h2><p class="seat-total"><strong>${summary.available_seats}</strong> of ${trip.capacity} seats free</p>
          <div class="seat-bar" aria-hidden="true">${Array.from({ length: Math.min(trip.capacity, 32) }, (_, index) => {
            const seat = (index + 0.5) * trip.capacity / Math.min(trip.capacity, 32);
            const tone = seat <= summary.confirmed_seats ? 'confirmed' : seat <= summary.confirmed_seats + summary.held_seats ? 'held' : 'free';
            return `<span class="${tone}"></span>`;
          }).join('')}</div>
          <div class="legend"><span><i class="confirmed"></i>Confirmed</span><span><i class="held"></i>Held</span><span><i class="free"></i>Free</span></div>
          ${summary.queue_blocked && !summary.closed ? '<p class="queue-note">Free seats are reserved for the first waiting group until it fits.</p>' : ''}
        </section>
        <section class="card side-card quick-actions" aria-label="Trip tools"><a class="button quiet" href="/api/trips/${trip.id}/manifest.csv" download><span aria-hidden="true">↓</span> Passenger CSV</a><button type="button" class="button quiet" data-action="update"><span aria-hidden="true">↗</span> Draft trip update</button></section>
        <section class="card side-card activity-card"><h2>Recent activity</h2><ul>${activity.slice(0, 5).map((entry) => `<li><i aria-hidden="true"></i><div><strong>${eventLabels[entry.kind] || esc(entry.kind)}</strong><span>${entry.name ? `${esc(entry.name)} · ` : ''}${date(entry.created_at)}</span></div></li>`).join('')}</ul></section>
      </aside>
    </div>`;
  renderPassengers();
}

function renderPassengers() {
  const { bookings, summary } = state.snapshot;
  const search = state.search.trim().toLowerCase();
  const statuses = { bookings: ['held', 'confirmed'], waitlist: ['waitlisted'], closed: ['cancelled', 'expired'] };
  const rows = bookings.filter((booking) => statuses[state.tab].includes(booking.status)
    && `${booking.name} ${booking.contact}`.toLowerCase().includes(search));
  const blanks = { bookings: 'No active bookings yet.', waitlist: 'Nobody is on the waiting list.', closed: 'No cancelled or expired bookings.' };
  const note = state.tab === 'waitlist' ? `<p class="list-note">${summary.closed ? 'Booking has closed. No further places will be offered.' : 'Groups are offered seats in order as space becomes available.'}</p>` : '';
  byId('passenger-results').innerHTML = note + (rows.length ? `<table>
    <thead><tr><th scope="col">Lead passenger</th><th scope="col">Seats</th><th scope="col">Status</th><th scope="col">${state.tab === 'waitlist' ? 'Queue' : 'Payment'}</th><th scope="col"><span class="visually-hidden">Actions</span></th></tr></thead>
    <tbody>${rows.map((booking) => {
      const status = booking.checked_in_at ? 'Boarded' : statusLabels[booking.status];
      const amount = booking.refund_due_pence ? `${money(booking.refund_due_pence)} refund due`
        : state.tab === 'closed' ? '—' : booking.balance_pence ? `${money(booking.balance_pence)} due` : 'Paid';
      let subtitle = booking.contact ? `<span>${esc(booking.contact)}</span>` : '';
      if (booking.hold_until) subtitle = `<span>Hold until ${date(booking.hold_until)}</span>`;
      return `<tr><th scope="row" class="passenger"><strong>${esc(booking.name)}</strong>${subtitle}</th><td>${booking.seats}</td>
        <td><span class="status ${booking.checked_in_at ? 'boarded' : booking.status}">${status}</span></td>
        <td class="row-payment">${booking.queue_position ? `#${booking.queue_position}` : amount}</td>
        <td class="row-actions"><button class="button small quiet" type="button" data-action="manage" data-id="${booking.id}" aria-label="Manage booking for ${esc(booking.name)}">Manage</button></td></tr>`;
    }).join('')}</tbody></table>` : `<p class="empty-row">${search ? 'No passengers match your search.' : blanks[state.tab]}</p>`);
}

function openModal(title, html, submitLabel, action) {
  byId('modal-title').textContent = title;
  byId('modal-body').innerHTML = html;
  byId('form-error').hidden = true;
  byId('submit-modal').textContent = submitLabel || '';
  byId('submit-modal').hidden = !action;
  byId('submit-modal').disabled = false;
  byId('dismiss-modal').textContent = action ? 'Cancel' : 'Close';
  dialogAction = action;
  if (!dialog.open) dialog.showModal();
  byId('modal-body').querySelector('[autofocus]')?.focus();
}

function readPence(value) {
  const [whole, fraction = ''] = value.split('.');
  return Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
}

function moneyInput(value = '') {
  return `<input name="amount" type="text" inputmode="decimal" pattern="[0-9]+([.][0-9]{1,2})?" value="${value}" required>`;
}

function newTrip() {
  openModal('Create a trip', `
    <label>Trip name<input name="title" maxlength="100" required autofocus placeholder="e.g. Manchester United v Liverpool"></label>
    <div class="field-pair"><label>Pickup town<input name="origin" maxlength="100" required></label><label>Destination<input name="destination" maxlength="100" required></label></div>
    <div class="field-pair"><label>Departure<input name="departure_at" type="datetime-local" required></label><label>Booking closes<input name="booking_closes_at" type="datetime-local" required></label></div>
    <p class="field-note">Enter both times in your device’s local time. The desk displays UK time.</p>
    <div class="field-pair three"><label>Seats<input name="capacity" type="number" min="1" max="100" value="16" required></label><label>Fare per seat (£)${moneyInput('35.00')}</label><label>Hold hours<input name="hold_hours" type="number" min="1" max="168" value="24" required></label></div>`, 'Create trip', async (values) => {
    const trip = await api('/trips', { method: 'POST', data: {
      title: values.title, origin: values.origin, destination: values.destination,
      departure_at: new Date(values.departure_at).toISOString(), booking_closes_at: new Date(values.booking_closes_at).toISOString(),
      capacity: Number(values.capacity), fare_pence: readPence(values.amount), hold_hours: Number(values.hold_hours),
    } });
    state.trips = await api('/trips');
    await loadTrip(trip.id);
    toast('Trip created.');
  });
}

function addBooking() {
  const { trip } = state.snapshot;
  openModal('Add booking', `<label>Lead passenger<input name="name" maxlength="100" required autofocus></label><label>Contact <span>(optional)</span><input name="contact" maxlength="150"></label><label>Seats<input name="seats" type="number" min="1" max="${trip.capacity}" value="1" required></label><p class="field-note">If the group cannot be seated together, it joins the waiting list.</p>`, 'Add booking', async (values) => {
    const booking = await api(`/trips/${trip.id}/bookings`, { method: 'POST', data: {
      name: values.name, contact: values.contact, seats: Number(values.seats),
    } });
    state.tab = booking.status === 'waitlisted' ? 'waitlist' : 'bookings';
    state.search = '';
    await loadTrip(trip.id, { refresh: true });
    toast(booking.status === 'waitlisted' ? 'Group added to the waiting list.' : 'Seats held.');
  });
}

function bookingFor(id) {
  return state.snapshot.bookings.find((booking) => booking.id === id);
}

function manageBooking(booking) {
  const actions = [];
  if (booking.status === 'held') actions.push(['payment', 'Record payment']);
  if (booking.refund_due_pence) actions.push(['refund', 'Record refund']);
  if (booking.status === 'confirmed' && !booking.checked_in_at) actions.push(['check-in', 'Check in']);
  if (['held', 'confirmed', 'waitlisted'].includes(booking.status) && !booking.checked_in_at) actions.push(['cancel', 'Cancel booking']);
  openModal(booking.name, `<dl class="booking-detail"><div><dt>Status</dt><dd>${booking.checked_in_at ? 'Boarded' : statusLabels[booking.status]}</dd></div><div><dt>Seats</dt><dd>${booking.seats}</dd></div><div><dt>Net paid</dt><dd>${money(booking.paid_pence)}</dd></div><div><dt>${booking.refund_due_pence ? 'Refund due' : 'Balance due'}</dt><dd>${money(booking.refund_due_pence || booking.balance_pence)}</dd></div>${booking.contact ? `<div><dt>Contact</dt><dd>${esc(booking.contact)}</dd></div>` : ''}</dl><div class="booking-actions">${actions.map(([action, label]) => `<button type="button" class="button ${action === 'cancel' ? 'danger' : 'quiet'}" data-action="${action}" data-id="${booking.id}">${label}</button>`).join('')}</div>`, null, null);
  dialog.querySelector('.booking-actions button, #dismiss-modal')?.focus();
}

function changeBooking(action, booking) {
  const refund = action === 'refund';
  const isMoney = refund || action === 'payment';
  const label = { payment: 'Record payment', refund: 'Record refund', cancel: 'Cancel booking', 'check-in': 'Check in' }[action];
  const endpoint = isMoney ? `${action}s` : action;
  const notes = {
    cancel: `Release ${booking.seats} ${booking.seats === 1 ? 'seat' : 'seats'} for ${esc(booking.name)}?${booking.paid_pence ? ` Record ${money(booking.paid_pence)} as refunded after returning it.` : ''}`,
    'check-in': `Mark all ${booking.seats} seats in ${esc(booking.name)}’s booking as boarded?`,
  };
  const fields = isMoney ? `<p class="field-note">Log money you have already ${refund ? 'returned' : 'received'} for ${esc(booking.name)}.</p><label>Amount (£)${moneyInput(((refund ? booking.refund_due_pence : booking.balance_pence) / 100).toFixed(2))}</label><label>Reference<input name="reference" maxlength="100" required placeholder="Bank reference or receipt number"></label>` : `<p>${notes[action]}</p>`;
  const tripId = state.snapshot.trip.id;
  openModal(label, fields, label, async (values) => {
    await api(`/trips/${tripId}/bookings/${booking.id}/${endpoint}`, {
      method: 'POST', ...(isMoney ? { data: { amount_pence: readPence(values.amount), reference: values.reference } } : {}),
    });
    await loadTrip(tripId, { refresh: true });
    toast({ payment: 'Payment recorded.', refund: 'Refund recorded.', cancel: 'Booking cancelled.', 'check-in': 'Group checked in.' }[action]);
  });
}

function draftUpdate() {
  const { trip, summary } = state.snapshot;
  const availability = summary.closed ? 'Bookings have closed.' : summary.waitlisted_groups || !summary.available_seats
    ? `We’re taking names for the waiting list until ${date(trip.booking_closes_at)}.`
    : `${summary.available_seats} ${summary.available_seats === 1 ? 'seat remains' : 'seats remain'}. Message the organiser to book.`;
  const message = `${trip.title}\nCoach from ${trip.origin} to ${trip.destination}.\nDeparture ${date(trip.departure_at)} UK time. ${money(trip.fare_pence)} return per seat.\n\n${availability}`;
  openModal('Draft trip update', `<label>Message<textarea name="message" rows="6" autofocus>${esc(message)}</textarea></label>`, 'Copy message', async (values) => {
    await navigator.clipboard.writeText(values.message);
    toast('Trip update copied.');
  });
}

function dispatch(event) {
  const button = event.target.closest('button');
  if (!button || button.disabled) return;
  if (button.dataset.tab) {
    state.tab = button.dataset.tab;
    desk.querySelectorAll('[data-tab]').forEach((tab) => tab.setAttribute('aria-pressed', tab === button));
    renderPassengers();
  }
  const { action, id } = button.dataset;
  if (action === 'new-trip') newTrip();
  if (action === 'add') addBooking();
  if (action === 'update') draftUpdate();
  if (action === 'manage') manageBooking(bookingFor(Number(id)));
  if (['payment', 'refund', 'cancel', 'check-in'].includes(action)) changeBooking(action, bookingFor(Number(id)));
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!dialogAction || byId('submit-modal').disabled) return;
  byId('form-error').hidden = true;
  byId('submit-modal').disabled = true;
  try {
    await dialogAction(Object.fromEntries(new FormData(form)));
    dialog.close();
  } catch (error) {
    byId('form-error').textContent = error.message;
    byId('form-error').hidden = false;
  } finally {
    byId('submit-modal').disabled = false;
  }
});

desk.addEventListener('click', dispatch);
byId('modal-body').addEventListener('click', dispatch);
desk.addEventListener('input', (event) => {
  if (event.target.id !== 'passenger-search') return;
  state.search = event.target.value;
  renderPassengers();
});
byId('new-trip').addEventListener('click', newTrip);
byId('close-modal').addEventListener('click', () => dialog.close());
byId('dismiss-modal').addEventListener('click', () => dialog.close());
picker.addEventListener('change', () => loadTrip(Number(picker.value)));

try {
  const [settings, trips] = await Promise.all([api('/settings'), api('/trips')]);
  state.demo = settings.demo;
  state.trips = trips;
  const requested = Number(new URL(location.href).searchParams.get('trip'));
  const selected = trips.find((trip) => trip.id === requested) || trips[0];
  if (selected) await loadTrip(selected.id);
  else { updatePicker(); renderDesk(); }
} catch (error) {
  pageError(error.message);
  desk.setAttribute('aria-busy', 'false');
  desk.innerHTML = '<p class="loading">The trip desk is unavailable.</p>';
}
