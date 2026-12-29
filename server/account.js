'use strict'
const el = id => document.getElementById(id)
const dialog = document.querySelector('dialog')
const filters = el('filters').querySelectorAll('button')
let challenge, enrollment, owner
let currentPage = 1
let filter = 'all'
let prefix = ''
let statusTimer
let managed, historyCursor
const statusText = (message = '', error = false) => {
  clearTimeout(statusTimer)
  el('status').textContent = message
  el('status').classList.toggle('error', error)
  if (message && !error) statusTimer = setTimeout(() => statusText(), 4500)
}

function auth(form = 'login', heading = 'Owner sign in') {
  owner = null
  dialog.close()
  el('dashboard').hidden = el('session').hidden = el('navigation').hidden = true
  el('auth').hidden = el('back').hidden = false
  el('heading').textContent = heading
  el('cancel').hidden = form === 'login'
  for (const id of ['login', 'mfa']) {
    el(id).reset()
    el(id).hidden = form !== id
  }
  el('inventory').replaceChildren()
  el('term').textContent = ''
  el('query').hidden = true
  currentPage = 1
  filter = 'all'
  prefix = ''
  el('username').textContent = el('uid').textContent = el('secret').textContent = ''
  el('confirm').hidden = true
  el('enroll').hidden = false
  for (const f of el('dashboard').querySelectorAll('form')) f.reset()
  if (form === 'login') challenge = enrollment = null
  statusText()
}

async function post(name, data = {}) {
  const request = () => fetch('/api/account/' + name, {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-Aethra': '1'},
    body: JSON.stringify(data), credentials: 'same-origin', redirect: 'error'
  })
  let response = await request()
  if (response.status === 401 && name !== 'refresh') {
    // Re-check inside the lock. Other tabs may already have rotated the cookie.
    const renew = async () => {
      const probe = await fetch('/api/account/me', {method:'POST', body:JSON.stringify({profileOnly:true}),
        headers:{'Content-Type':'application/json', 'X-Aethra':'1'}})
      if (probe.status === 401) await post('refresh')
      return request()
    }
    response = navigator.locks ? await navigator.locks.request('aethra-refresh', renew) : await renew()
  }
  if (response.status === 401) auth()
  const body = await response.json()
  if (!response.ok) throw new Error(body.error || 'Request failed')
  return body
}

function action(fn) {
  return async event => {
    event.preventDefault()
    const form = event.currentTarget
    const values = form instanceof HTMLFormElement ? Object.fromEntries(new FormData(form)) : {}
    const button = event.submitter || form
    const submitting = dialog.contains(form)
    if (submitting) el('dismiss').disabled = true
    const managing = el('manage').contains(form) && submitting
    if (managing) el('manage').inert = true
    button.disabled = true
    el('dialogError').textContent = ''
    statusText()
    try { await fn(values, button.value) }
    catch (error) {
      if (dialog.open) el('dialogError').textContent = error.message
      else statusText(error.message, true)
    } finally {
      if (submitting) el('dismiss').disabled = false
      if (managing) el('manage').inert = false
      button.disabled = false
    }
  }
}

function openDialog(section, title) {
  el('resultTitle').textContent = title
  el('dialogError').textContent = ''
  el('dialogNotice').textContent = ''
  for (const id of ['issue', 'redeem', 'output', 'batch', 'manage']) el(id).hidden = section !== id
  el('dismiss').textContent = ['issue', 'redeem'].includes(section) ? 'Cancel' : 'Done'
  el('dismiss').disabled = false
  if (!dialog.open) dialog.showModal()
}
dialog.oncancel = event => {
  if (el('dismiss').disabled) event.preventDefault()
}

function keyReveal(parent, value, label) {
  const control = el('keyField').content.firstElementChild.cloneNode(true)
  const display = control.querySelector('.key-value')
  const reveal = control.querySelector('.toggle')
  const copy = control.querySelector('.copy')
  control.setAttribute('aria-label', label)
  parent.append(control)
  let timer, feedback

  function describe(button, text) {
    button.title = text
    button.setAttribute('aria-label', text)
  }

  function mask() {
    clearTimeout(timer)
    display.textContent = value.length > 8 ? value.slice(0, 3) + '••••••••' + value.slice(-4) : '••••'
    control.classList.remove('revealed')
    describe(reveal, 'Reveal ' + label)
    reveal.setAttribute('aria-pressed', 'false')
  }

  mask()
  reveal.onclick = () => {
    if (control.classList.contains('revealed')) return mask()
    control.classList.add('revealed')
    describe(reveal, 'Hide ' + label)
    reveal.setAttribute('aria-pressed', 'true')
    display.replaceChildren()
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
      display.textContent = value
    } else {
      for (const [index, char] of [...value].entries()) {
        add(display, 'span', char).animate(
          [{opacity:0, color:'#50caff'}, {opacity:1, color:'#e5f4ff'}],
          {duration:180, delay:index * 280 / value.length, fill:'backwards'}
        )
      }
    }
    timer = setTimeout(mask, 5000)
  }

  describe(copy, 'Copy ' + label)
  copy.onclick = async () => {
    const inDialog = dialog.contains(control)
    if (inDialog) el('dialogError').textContent = ''
    try {
      await navigator.clipboard.writeText(value)
      if (!control.isConnected) return
      clearTimeout(feedback)
      copy.classList.add('copied')
      describe(copy, 'Copied')
      feedback = setTimeout(() => {
        copy.classList.remove('copied')
        describe(copy, 'Copy ' + label)
      }, 1800)
    } catch {
      if (!control.isConnected) return
      const message = 'Could not copy. Reveal and select the value instead.'
      if (inDialog) el('dialogError').textContent = message
      else statusText(message, true)
    }
  }

  if (dialog.contains(control)) {
    parent.dataset.label = label
    dialog.addEventListener('close', () => {
      clearTimeout(timer)
      clearTimeout(feedback)
      control.remove()
    }, {once:true})
  }
}

function show(title, hint, value, label, lid) {
  el('resultHint').textContent = hint
  keyReveal(el('result'), value, label)
  el('issuedId').hidden = !lid
  if (lid) keyReveal(el('issuedId'), lid, 'license ID')
  openDialog('output', title)
  el('result').querySelector('button').focus()
}
dialog.onclose = () => {
  el('resultHint').textContent = ''
  el('redeem').reset()
  el('metadata').reset()
  el('events').replaceChildren()
  const download = el('downloadKeys')
  if (download.hasAttribute('href')) {
    URL.revokeObjectURL(download.href)
    download.removeAttribute('href')
  }
  managed = null
}

function add(parent, tag, text) {
  const node = document.createElement(tag)
  node.textContent = text
  parent.append(node)
  return node
}

const labels = {
  all:'All licenses', unused:'Unused', redeemed:'Redeemed', expired:'Expired', revoked:'Revoked',
  suspended:'Paused', upcoming:'Expiring soon'
}
const eventLabels = {
  license_issued:'Generated', license_redeemed:'Redeemed', pair_requested:'Pairing code issued',
  device_paired:'Device paired', device_reset:'HWID reset', admin_device_reset:'HWID reset by owner',
  license_revoked:'Revoked', license_updated:'Label or notes updated', license_suspended:'Paused',
  license_resumed:'Resumed', license_extended:'Extended'
}
const date = (epoch, options = {dateStyle:'medium'}) => new Date(epoch * 1000).toLocaleString(undefined, options)

function showEvents(result) {
  for (const event of result.events) {
    const item = add(el('events'), 'li', '')
    add(item, 'span', eventLabels[event.event])
    add(item, 'time', date(event.at, {dateStyle:'medium', timeStyle:'short'})).dateTime =
      new Date(event.at * 1000).toISOString()
  }
  if (!el('events').childElementCount) add(el('events'), 'li', 'No recorded activity.')
  historyCursor = result.next
  el('older').hidden = !historyCursor
}

async function refreshDetails() {
  const result = await post('license-details', {lid:managed.lid})
  el('events').replaceChildren()
  showEvents(result)
  el('suspend').textContent = managed.suspended ? 'Resume license' : 'Pause license'
  return result
}

async function manage(item) {
  el('licenses').inert = true
  let detail
  try {
    detail = await post('license-details', {lid:item.lid})
  } finally { el('licenses').inert = false }
  managed = {...item}
  el('events').replaceChildren()
  showEvents(detail)
  el('suspend').textContent = managed.suspended ? 'Resume license' : 'Pause license'
  keyReveal(el('manageId'), item.lid, 'license ID')
  el('metadata').elements.label.value = detail.label
  el('metadata').elements.notes.value = detail.notes
  el('suspend').hidden = Boolean(item.revoked)
  el('extend').hidden = Boolean(item.revoked) || !item.days
  el('extend').reset()
  openDialog('manage', detail.label || 'License details')
}

el('older').onclick = action(async () => {
  showEvents(await post('license-details', {lid:managed.lid, before:historyCursor}))
})
el('metadata').onsubmit = action(async data => {
  await post('update-license', {...data, lid:managed.lid})
  const details = await refreshDetails()
  el('resultTitle').textContent = details.label || 'License details'
  el('dialogNotice').textContent = 'Details saved.'
  await loadInventory()
})
el('suspend').onclick = action(async () => {
  const suspended = !managed.suspended
  if (suspended && !confirm('Pause this license and end its active sessions?')) return
  await post('suspend-license', {lid:managed.lid, suspended})
  managed.suspended = suspended
  await refreshDetails()
  el('dialogNotice').textContent = suspended ? 'License paused.' : 'License resumed.'
  await loadInventory()
})
el('extend').onsubmit = action(async data => {
  const result = await post('extend-license', {lid:managed.lid, days:Number(data.days)})
  el('extend').reset()
  await refreshDetails()
  el('dialogNotice').textContent = result.expires ? 'New expiry ' + date(result.expires) + '.' : 'Plan duration extended.'
  await loadInventory()
})

function renderLicense(item) {
  const {lid, label, days, uid, state, issued_at, expires, paired, paused, reset_after, upcoming} = item
  const row = add(el('inventory'), 'tr', '')
  row.className = 'license'
  row.dataset.lid = lid
  const identity = add(row, 'td', '')
  keyReveal(identity, lid, 'license ID')
  const meta = add(identity, 'div', '')
  meta.className = 'license-meta'
  const id = add(meta, 'button', label || 'View details')
  id.className = 'id'
  id.title = owner.admin ? 'View license details and history' : 'View license ID'
  if (owner.admin) id.onclick = action(() => manage(item))
  else id.onclick = () => show('License ID', labels[state], lid, 'license ID')
  if (issued_at) add(meta, 'small', 'Issued ' + date(issued_at))
  add(row, 'td', days ? days + ' days' : 'Lifetime')
  const badge = add(add(row, 'td', ''), 'span', labels[state])
  badge.dataset.status = state
  const expiry = add(row, 'td', expires ? date(expires) : '—')
  if (upcoming) expiry.classList.add('expiring')
  const legacy = uid && uid !== owner.uid
  const device = legacy ? 'Legacy account' : paused ? 'Paused' : paired ? 'Paired' : 'Unpaired'
  add(row, 'td', device)
  const actions = add(row, 'td', '')
  const usable = uid === owner.uid && state === 'redeemed'
  if (usable && (!paired || paused)) {
    const pair = add(actions, 'button', paired ? 'Reconnect' : 'Pair device')
    pair.onclick = action(async () => {
      const {code} = await post('pair', {lid})
      show('Pairing code', 'Enter this code in your client within five minutes.', code, 'pairing code')
    })
  }
  if (paired && uid === owner.uid && state !== 'revoked' && (owner.admin || usable)) {
    if (!owner.admin && reset_after * 1000 > Date.now()) {
      add(actions, 'small', 'Reset available ' + new Date(reset_after * 1000).toLocaleString())
    } else {
      const reset = add(actions, 'button', 'Reset HWID')
      reset.onclick = action(async () => {
        if (!confirm('Disconnect this device and end its sessions?')) return
        await post(owner.admin ? 'reset-device' : 'reset', {lid})
        await loadInventory()
        statusText('Device disconnected.')
      })
    }
  }
  if (owner.admin && state !== 'revoked') {
    const revoke = add(actions, 'button', 'Revoke')
    revoke.className = 'danger'
    revoke.onclick = action(async () => {
      if (!confirm('Permanently revoke license ' + lid + ' and end its sessions?')) return
      await post('revoke', {lid})
      await loadInventory()
      statusText('License revoked.')
    })
  }
  if (!actions.childElementCount) actions.textContent = '—'
}

async function loadInventory(page = currentPage, status = filter, search = prefix, focus) {
  const catalog = el('catalog')
  const session = owner
  el('licenses').inert = true
  catalog.setAttribute('aria-busy', 'true')
  try {
    const result = await post(owner.admin ? 'inventory' : 'me', {page, status, search, focus})
    if (session !== owner) return
    currentPage = result.page
    filter = status
    prefix = search
    el('search').elements.search.value = search
    el('query').hidden = !search
    el('term').textContent = search
    for (const button of filters) {
      const name = button.dataset.status
      button.setAttribute('aria-pressed', name === status)
      button.querySelector('strong').textContent = result.counts[name] || 0
    }
    el('listTitle').textContent = status === 'upcoming' ? 'Expiring in the next 14 days' :
      status === 'all' ? labels.all : labels[status] + ' licenses'
    el('inventory').replaceChildren()
    result.licenses.forEach(renderLicense)
    const total = result.counts[status] || 0
    el('empty').hidden = total > 0
    el('empty').textContent = search || status !== 'all' ? 'No matching licenses.' :
      owner.admin ? 'No licenses yet. Generate your first license above.' : 'No licenses linked yet.'
    el('range').textContent = total + (total === 1 ? ' license' : ' licenses')
    el('page').textContent = 'Page ' + currentPage + ' of ' + result.pages
    el('previous').disabled = currentPage === 1
    el('next').disabled = currentPage === result.pages
  } finally {
    el('licenses').inert = false
    catalog.removeAttribute('aria-busy')
  }
}

function selectTab(name) {
  for (const id of ['licenses', 'security']) {
    el(id).hidden = name !== id
    el(id + 'Tab').setAttribute('aria-pressed', name === id)
  }
  statusText()
}
el('securityTab').onclick = el('unlock').onclick = () => selectTab('security')
el('licensesTab').onclick = action(async () => {
  selectTab('licenses')
  if (!el('licenses').inert) await loadInventory()
})
for (const button of filters) {
  button.onclick = action(() => loadInventory(1, button.dataset.status))
}
el('search').onsubmit = action(data => loadInventory(1, filter, data.search.trim()))
el('clear').onclick = action(() => loadInventory(1, filter, ''))
for (const [id, step] of [['previous', -1], ['next', 1]]) {
  el(id).onclick = () => {
    statusText()
    loadInventory(currentPage + step).catch(error => statusText(error.message, true))
  }
}

async function dashboard() {
  owner = await post('me', {profileOnly:true})
  el('auth').hidden = el('back').hidden = true
  el('dashboard').hidden = el('session').hidden = el('navigation').hidden = false
  el('username').textContent = owner.username
  el('uid').textContent = owner.uid
  el('factors').textContent = 'Authenticator ' + (owner.totp ? 'enabled' : 'off') + ' · Passkeys ' + owner.passkeys
  el('addTotp').hidden = owner.totp
  el('admin').hidden = !owner.admin
  el('setup').hidden = el('locked').hidden = owner.admin
  selectTab(owner.admin ? 'licenses' : 'security')
  if (owner.admin) await loadInventory()
}

el('cancel').onclick = () => auth()
el('login').onsubmit = action(async data => {
  challenge = await post('login', data)
  el('login').reset()
  if (!challenge.ticket) return dashboard()
  auth('mfa', 'Verify your identity')
  el('useKey').hidden = !challenge.options
  el('useCode').hidden = !challenge.totp
})
async function finishLogin(data) {
  try {
    await post('mfa', {...data, ticket:challenge.ticket})
    challenge = null
    el('mfa').reset()
    await dashboard()
  } catch (error) { auth(); throw error }
}
el('mfa').onsubmit = action(finishLogin)
el('useKey').onclick = action(async () => {
  if (!window.PublicKeyCredential?.parseRequestOptionsFromJSON) throw new Error('Use a browser with passkey support.')
  const publicKey = PublicKeyCredential.parseRequestOptionsFromJSON(challenge.options)
  const credential = await navigator.credentials.get({publicKey})
  await finishLogin({credential:credential.toJSON()})
})

async function finishEnrollment(data) {
  try {
    await post('confirm', {...data, ...enrollment})
    auth()
    statusText('Security settings updated. Sign in again.')
  } finally {
    el('secret').textContent = ''
    el('confirm').hidden = true
    el('enroll').hidden = false
    el('confirm').reset()
  }
}
el('enroll').onsubmit = action(async (data, kind) => {
  el('enroll').reset()
  const result = await post('enroll', {...data, kind})
  enrollment = {kind, ticket:result.ticket}
  if (kind === 'totp') {
    el('secret').textContent = result.secret
    el('enroll').hidden = true
    el('confirm').hidden = false
  } else {
    if (!window.PublicKeyCredential?.parseCreationOptionsFromJSON) throw new Error('Use a browser with passkey support.')
    const publicKey = PublicKeyCredential.parseCreationOptionsFromJSON(result.options)
    const credential = await navigator.credentials.create({publicKey})
    await finishEnrollment({credential:credential.toJSON()})
  }
})
el('confirm').onsubmit = action(finishEnrollment)
el('admin').onclick = () => openDialog('issue', 'Generate license')
el('openRedeem').onclick = () => openDialog('redeem', 'Redeem license')
el('redeem').onsubmit = action(async data => {
  const {lid} = await post('redeem', {key:data.key.trim()})
  dialog.close()
  await loadInventory(1, 'all', '', lid)
  statusText('License redeemed.')
})
el('issue').onsubmit = action(async data => {
  const days = Number(data.days === 'custom' ? data.duration : data.days)
  const count = Number(data.count)
  let lid
  if (count === 1) {
    const result = await post('issue', {days})
    lid = result.lid
    show('License generated', 'Copy the license key before closing. You can only see it here.', result.key, 'license key', lid)
  } else {
    const {licenses} = await post('bulk-issue', {days, count})
    const rows = ['license_id,license_key,days', ...licenses.map(item => [item.lid, item.key, days].join(','))]
    el('downloadKeys').href = URL.createObjectURL(new Blob([rows.join('\r\n') + '\r\n'], {type:'text/csv'}))
    el('batchHint').textContent = count + ' keys generated. Save the CSV before closing this dialog.'
    openDialog('batch', 'License batch generated')
  }
  // An expired session during refresh would close the only copy of the keys.
  await new Promise(resolve => dialog.addEventListener('close', resolve, {once:true}))
  if (owner) await loadInventory(1, 'all', '', lid)
})
el('issue').elements.days.onchange = event => {
  const custom = event.target.value === 'custom'
  el('customDays').hidden = el('issue').elements.duration.disabled = !custom
}
for (const id of ['leave', 'everywhere']) {
  el(id).onclick = action(async () => {
    await post('logout', {everywhere:id === 'everywhere'})
    auth()
  })
}
window.addEventListener('pageshow', event => { if (event.persisted) location.reload() })
dashboard().catch(error => {
  if (error.message !== 'Sign in again') statusText(error.message, true)
}).finally(() => { el('auth').inert = false })
