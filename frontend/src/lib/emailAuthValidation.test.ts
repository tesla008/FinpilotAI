import { describe, expect, it } from 'vitest'
import { validateEmail, validateEmailAuth, validateName, validatePassword } from './emailAuthValidation'

describe('validateEmail', () => {
  it.each(['a@b.co', 'asha.rao+demo@example.com', 'x_y-z@sub.domain.in', '  padded@example.com  '])('accepts %j', (v) => {
    expect(validateEmail(v)).toBeNull()
  })

  it.each([
    ['', 'Enter your email.'],
    ['   ', 'Enter your email.'],
    ['plainaddress', 'Enter a valid email address, like name@example.com.'],
    ['missing-domain@', 'Enter a valid email address, like name@example.com.'],
    ['@no-local.com', 'Enter a valid email address, like name@example.com.'],
    ['no-dot@domain', 'Enter a valid email address, like name@example.com.'],
    ['two@@example.com', 'Enter a valid email address, like name@example.com.'],
    ['spa ce@example.com', 'Enter a valid email address, like name@example.com.'],
    ['a@b..com', 'Enter a valid email address, like name@example.com.'],
    [`${'a'.repeat(250)}@b.co`, 'Enter a valid email address, like name@example.com.'],
  ])('rejects %j', (v, message) => {
    expect(validateEmail(v)).toBe(message)
  })
})

describe('validatePassword', () => {
  it('requires 6 to 128 characters', () => {
    expect(validatePassword('')).toBe('Enter a password.')
    expect(validatePassword('12345')).toBe('Use at least 6 characters.')
    expect(validatePassword('123456')).toBeNull()
    expect(validatePassword('x'.repeat(128))).toBeNull()
    expect(validatePassword('x'.repeat(129))).toBe('Use at most 128 characters.')
  })

  it('does not trim: spaces count as characters', () => {
    expect(validatePassword('      ')).toBeNull()
  })
})

describe('validateName', () => {
  it('requires a non-blank name of at most 80 characters', () => {
    expect(validateName('')).toBe('Enter your name.')
    expect(validateName('  \n ')).toBe('Enter your name.')
    expect(validateName('Asha Rao')).toBeNull()
    expect(validateName('अनन्या 日本')).toBeNull()
    expect(validateName('x'.repeat(81))).toBe('Name can be at most 80 characters.')
  })
})

describe('validateEmailAuth', () => {
  const good = { name: 'Asha', email: 'a@b.co', password: 'secret1' }

  it('only checks the name when creating an account', () => {
    expect(validateEmailAuth('signin', { ...good, name: '' })).toEqual({})
    expect(validateEmailAuth('signup', { ...good, name: '' })).toEqual({ name: 'Enter your name.' })
  })

  it('reports every bad field at once', () => {
    expect(Object.keys(validateEmailAuth('signup', { name: '', email: 'nope', password: '1' })).sort()).toEqual(['email', 'name', 'password'])
  })
})
