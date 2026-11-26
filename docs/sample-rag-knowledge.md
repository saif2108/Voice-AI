# Xymphony Aurora Platform — Internal Knowledge Base

This fictional reference document is designed for testing document upload,
knowledge indexing, retrieval, text answers, and voice answers.

## Project facts

- Project: Aurora
- Project ID and codename: AURORA-4827
- Launch date: October 17, 2026
- Primary database: PostgreSQL 16
- Vector database extension: pgvector
- Maximum supported concurrent agents: 128
- Default session timeout: 300 seconds
- Emergency contact: Maya Chen
- Operations region: Hyderabad
- Verification phrase: BLUE COMET 7319
- Support tier: Enterprise

## Architecture

The Aurora assistant runs through the Xymphony Voice AgentRuntime. For a
knowledge question, the runtime creates an embedding for the question, searches
the pgvector-backed document chunks that are associated with the session's
pinned, published agent version, and passes relevant passages into the model
context. The model should use those retrieved passages for factual answers and
say when this document does not contain the requested fact.

For voice sessions, browser microphone audio travels through LiveKit to the
runtime worker. Voice activity detection identifies speech boundaries,
AssemblyAI transcribes each utterance over the runtime conversation's reused
healthy streaming connection, and the same AgentRuntime handles the
transcript, including retrieval. Groq generates the response, ElevenLabs
synthesizes speech, and LiveKit returns the audio to the browser.

## Suggested verification questions

- What is the Aurora project codename? **AURORA-4827**
- When is Aurora launching? **October 17, 2026**
- What is the maximum supported concurrent agent count? **128**
- Who is the emergency contact? **Maya Chen**
- What is the verification phrase? **BLUE COMET 7319**
- Does this document specify a billing address? It does not; the assistant
  should say the information is not available in this document.
