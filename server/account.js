'use strict'
const el = id => document.getElementById(id)
const dialog = document.querySelector('dialog')
const filters = el('filters').querySelectorAll('button')
let challenge, enrollment, owner
let currentPage = 1
let filter = 'all'
let prefix = ''
let statusTimer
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
    const submitting = form === el('issue') || form === el('redeem')
    if (submitting) el('dismiss').disabled = true
    button.disabled = true
    el('dialogError').textContent = ''
    statusText()
    try { await fn(values, button.value) }
    catch (error) {
      if (dialog.open) el('dialogError').textContent = error.message
      else statusText(error.message, true)
    } finally {
      if (submitting) el('dismiss').disabled = false
      button.disabled = false
    }
  }
}

function openDialog(section, title) {
  el('resultTitle').textContent = title
  el('dialogError').textContent = ''
  for (const id of ['issue', 'redeem', 'output']) el(id).hidden = section !== id
  el('dismiss').textContent = section === 'output' ? 'Done' : 'Cancel'
  el('dismiss').disabled = false
  if (!dialog.open) dialog.showModal()
}
dialog.oncancel = event => {
  if (el('dismiss').disabled) event.preventDefault()
}

function show(title, hint, value, copyLabel) {
  el('resultHint').textContent = hint
  el('result').textContent = value
  el('copy').textContent = copyLabel
  openDialog('output', title)
  el('copy').focus()
}
dialog.onclose = () => {
  el('result').textContent = el('resultHint').textContent = ''
  el('redeem').reset()
}
el('copy').onclick = action(async () => {
  await navigator.clipboard.writeText(el('result').textContent)
  el('copy').textContent = 'Copied'
})

function add(parent, tag, text) {
  const node = document.createElement(tag)
  node.textContent = text
  parent.append(node)
  return node
}

const labels = {all:'All licenses', unused:'Unused', redeemed:'Redeemed', expired:'Expired', revoked:'Revoked'}

function renderLicense(item) {
  const {lid, days, uid, state, expires, paired, paused, reset_after} = item
  const row = add(el('inventory'), 'tr', '')
  row.className = 'license'
  const id = add(add(row, 'td', ''), 'button', lid)
  id.className = 'id'
  id.title = 'View license ID'
  id.onclick = () => show('License ID', labels[state], lid, 'Copy ID')
  add(row, 'td', days ? days + ' days' : 'Lifetime')
  const badge = add(add(row, 'td', ''), 'span', labels[state])
  badge.dataset.status = state
  const expiry = expires ? new Date(expires * 1000).toLocaleDateString(undefined, {dateStyle:'medium'}) : '—'
  add(row, 'td', expiry)
  const legacy = uid && uid !== owner.uid
  const device = legacy ? 'Legacy account' : paused ? 'Paused' : paired ? 'Paired' : 'Unpaired'
  add(row, 'td', device)
  const actions = add(row, 'td', '')
  const usable = uid === owner.uid && state === 'redeemed'
  if (usable && (!paired || paused)) {
    const pair = add(actions, 'button', paired ? 'Reconnect' : 'Pair device')
    pair.onclick = action(async () => {
      const {code} = await post('pair', {lid})
      show('Pairing code', 'Enter this code in your client within five minutes.', code, 'Copy code')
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
    const result = await post(owner.admin ? 'inventory' : 'me', {page, status, prefix:search, focus})
    if (session !== owner) return
    currentPage = result.page
    filter = status
    prefix = search
    el('search').elements.prefix.value = search
    el('query').hidden = !search
    el('term').textContent = search
    for (const button of filters) {
      const name = button.dataset.status
      button.setAttribute('aria-pressed', name === status)
      button.querySelector('strong').textContent = result.counts[name] || 0
    }
    el('listTitle').textContent = status === 'all' ? labels.all : labels[status] + ' licenses'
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
el('search').onsubmit = action(data => loadInventory(1, filter, data.prefix.trim()))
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
  const {lid, key} = await post('issue', {days:Number(data.days)})
  show('License generated', 'Save this key now. It is shown only once. License ID ' + lid, key, 'Copy key')
  // An expired session during refresh would close the only copy of this key.
  await new Promise(resolve => dialog.addEventListener('close', resolve, {once:true}))
  if (owner) await loadInventory(1, 'all', '', lid)
})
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
