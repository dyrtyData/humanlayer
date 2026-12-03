import { generateTaskSummary } from '@humanlayer/ai/generate-task-summary'
import * as Sentry from '@sentry/node'

import { createRiptideReliableLanguageModel } from '../../../lib/reliable-language-model'
import { apiBaseOrgRequired } from '../../base'

export const generateTitleProcedure = apiBaseOrgRequired.ai.generateTitle.handler(async ({ input, errors }) => {
	try {
		const title = await generateTaskSummary(input.text, { model: createRiptideReliableLanguageModel('haiku') })
		return { title }
	} catch (error) {
		// Self-host: no Anthropic/OpenAI key -> fall back to the first words of the prompt instead of blocking task creation.
		const fallback = input.text.replace(/\s+/g, ' ').trim().slice(0, 60)
		if (fallback.length > 0) return { title: fallback }
		Sentry.captureException(error)
		throw errors.INTERNAL_SERVER_ERROR()
	}
})
