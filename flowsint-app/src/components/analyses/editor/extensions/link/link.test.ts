import { describe, expect, it } from 'vitest'
import { getSchema } from '@tiptap/core'
import Document from '@tiptap/extension-document'
import Paragraph from '@tiptap/extension-paragraph'
import Text from '@tiptap/extension-text'
import { Link } from './link'

const renderHref = (href: string) => {
  const { link } = getSchema([Document, Paragraph, Text, Link]).marks
  const [, attrs] = link.spec.toDOM!(link.create({ href }), true) as [string, { href: string }]
  return attrs.href
}

describe('Link', () => {
  it.each([
    'javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    'java\tscript:alert(1)',
    'data:text/html,x'
  ])('strips the unsafe href %j', (href) => {
    expect(renderHref(href)).toBe('')
  })

  it('keeps a web link', () => {
    expect(renderHref('https://example.com/a')).toBe('https://example.com/a')
  })
})
