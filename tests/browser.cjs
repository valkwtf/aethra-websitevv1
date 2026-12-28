const {chromium} = require('playwright')
const fs = require('node:fs')
const path = require('node:path')
const assert = require('node:assert/strict')

async function test() {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({ignoreHTTPSErrors:true, viewport:{width:1280, height:800}})
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    const cdp = await page.context().newCDPSession(page)
    await cdp.send('WebAuthn.enable')
    await cdp.send('WebAuthn.addVirtualAuthenticator', {options:{
      protocol:'ctap2', transport:'internal', hasResidentKey:true, hasUserVerification:true,
      isUserVerified:true, automaticPresenceSimulation:true,
    }})
    page.setDefaultTimeout(9000)
    await page.goto(process.argv[2])
    await page.locator('a[href="/account"]').click()
    await page.locator('#auth:not([inert])').waitFor()
    assert.equal(await page.locator('#register, #recover, input[type=email]').count(), 0)
    const password = fs.readFileSync(path.join(process.argv[3], 'password'), 'utf8')
    const fill = (selector, text) => page.locator(selector).fill(text)
    const click = selector => page.locator(selector).click()
    const login = async () => {
      await fill('#login [name=username]', 'test-owner')
      await fill('#login [name=password]', password)
      await click('#login > button')
    }
    await login()
    await page.locator('#setup').waitFor()
    await fill('#enroll input', password)
    await click('#enroll button[value=passkey]')
    await page.locator('#login').waitFor()
    await login()
    await click('#useKey')
    await page.locator('#dashboard').waitFor()
    await page.locator('#admin').waitFor()
    assert.match(await page.locator('#factors').innerText(), /Passkeys 1/)
    await click('#issue button')
    await page.locator('dialog[open]').waitFor()
    const lid = (await page.locator('#resultHint').innerText()).split('License ID ')[1]
    assert(lid)
    assert.equal((await page.locator('#result').innerText()).length > 0, true)
    await click('dialog button')
    await page.locator('#inventory .license').filter({hasText:lid}).waitFor()
    page.once('dialog', dialog => dialog.accept())
    await page.locator('#inventory .license').filter({hasText:lid}).locator('button', {hasText:'Revoke'}).click()
    await page.locator('#inventory .license').filter({hasText:lid}).getByText('Revoked').waitFor()
    await page.setViewportSize({width:375, height:850})
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await click('#leave')
    await page.locator('#auth').waitFor()
    assert.deepEqual(errors, [])
  } finally { await browser.close() }
}
test().catch(error => { console.error(error); process.exitCode = 1 })
