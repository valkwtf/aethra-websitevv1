'use strict'
const el = id => document.getElementById(id)
let challenge, enrollment
const statusText = (message = '', error = false) => {
  el('status').textContent = message
  el('status').classList.toggle('error', error)
}

function auth(form = 'login', heading = 'Owner sign in') {
  el('dashboard').hidden = el('leave').hidden = true
  el('auth').hidden = el('back').hidden = false
  el('heading').textContent = heading
  el('cancel').hidden = form === 'login'
  for (const id of ['login', 'mfa']) {
    el(id).reset()
    el(id).hidden = form !== id
  }
  el('licenses').replaceChildren()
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
      const probe = await fetch('/api/account/me', {method:'POST', body:'{}',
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
    button.disabled = true
    statusText()
    try { await fn(values, button.value) }
    catch (error) {
      statusText(error.message, true)
      el('status').scrollIntoView({block:'nearest'})
    } finally { button.disabled = false }
  }
}

function show(title, hint, secret) {
  el('resultTitle').textContent = title
  el('resultHint').textContent = hint
  el('result').textContent = secret
  document.querySelector('dialog').showModal()
}
document.querySelector('dialog').onclose = () => { el('result').textContent = '' }

function add(parent, tag, text) {
  const node = document.createElement(tag)
  node.textContent = text
  parent.append(node)
  return node
}

function renderLicense(item) {
  const {lid, days, expires, revoked, paired, paused, reset_after} = item
  const expired = expires && expires * 1000 <= Date.now()
  const box = add(el('licenses'), 'div', '')
  box.className = 'license'
  add(box, 'strong', days ? days + ' days' : 'Lifetime')
  add(box, 'p', revoked ? 'Revoked' : expired ? 'Expired' : expires ?
    'Expires ' + new Date(expires * 1000).toLocaleDateString() : 'No expiry')
  add(box, 'code', lid)
  if (expired || revoked) return
  if (!paired || paused) {
    add(box, 'button', paused && paired ? 'Reconnect device' : 'Pair device').onclick = action(async () => {
      const {code} = await post('pair', {lid})
      show('Pairing code', 'Enter this code in your client within five minutes. Keep it private.', code)
    })
  }
  if (paired) {
    if (reset_after * 1000 > Date.now()) {
      add(box, 'p', 'Device reset available ' + new Date(reset_after * 1000).toLocaleString())
    } else {
      const reset = add(box, 'button', 'Reset device')
      reset.className = 'quiet'
      reset.onclick = action(async () => {
        if (confirm('Disconnect the current device and end its sessions? A cooldown applies.')) {
          await post('reset', {lid})
          await dashboard()
        }
      })
    }
  }
}

async function dashboard() {
  const user = await post('me')
  el('auth').hidden = el('back').hidden = true
  el('dashboard').hidden = el('leave').hidden = false
  el('username').textContent = user.username
  el('uid').textContent = user.uid
  el('factors').textContent = 'Authenticator ' + (user.totp ? 'enabled' : 'off') + ' · Passkeys ' + user.passkeys
  el('addTotp').hidden = user.totp
  el('admin').hidden = !user.admin
  el('setup').hidden = user.admin
  el('licenses').replaceChildren()
  user.licenses.forEach(renderLicense)
  if (!user.licenses.length) add(el('licenses'), 'p', 'No licenses linked yet.')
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
el('redeem').onsubmit = action(async data => {
  await post('redeem', {key:data.key.trim()})
  el('redeem').reset()
  await dashboard()
})
el('issue').onsubmit = action(async data => {
  const {lid, key} = await post('issue', {days:Number(data.days)})
  show('License issued', 'Save the key now. It is shown only once. License ID ' + lid, key)
})
el('revoke').onsubmit = action(async data => {
  if (confirm('Permanently revoke this license and end all client sessions?')) {
    await post('revoke', {lid:data.lid.trim()})
    el('revoke').reset()
    await dashboard()
    statusText('License revoked.')
  }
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
