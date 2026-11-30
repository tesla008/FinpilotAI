import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import { FormattedMessage } from './FormattedMessage'

describe('FormattedMessage', () => {
  it('renders **bold** and _italic_ as elements without the markers', () => {
    const { container } = render(<FormattedMessage text={'You spent **₹4,200** today.\n\n_Educational only._'} />)
    expect(container.querySelector('strong')?.textContent).toBe('₹4,200')
    expect(container.querySelector('em')?.textContent).toBe('Educational only.')
    expect(container.textContent).not.toContain('**')
  })

  it('leaves snake_case identifiers alone', () => {
    const { container } = render(<FormattedMessage text="set ANTHROPIC_API_KEY and my_var_name" />)
    expect(container.querySelector('em')).toBeNull()
    expect(container.textContent).toBe('set ANTHROPIC_API_KEY and my_var_name')
  })

  it('never turns message text into HTML', () => {
    const { container } = render(<FormattedMessage text={'<img src=x onerror=alert(1)> **hi**'} />)
    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).toContain('<img src=x onerror=alert(1)>')
  })
})
