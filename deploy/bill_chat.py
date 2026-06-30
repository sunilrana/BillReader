import google.generativeai as genai
import os
import sys
import math
from PIL import Image

# Your Gemini API key ───────────────────────────────────────────────────────
API_KEY = "YOUR_GEMINI_API_KEY_HERE"

KNOWLEDGE_FILE = "electricity_knowledge.txt"  


def load_and_chunk(filepath):
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    raw_sections = content.split("--- ")
    chunks = []
    for section in raw_sections:
        section = section.strip()
        if len(section) > 30:
            chunks.append(section)
    return chunks


def embed_text(text):
    result = genai.embed_content(
        model="models/gemini-embedding-2-preview",
        content=text,
        task_type="retrieval_document"
    )
    return result["embedding"]


def cosine_similarity(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    mag_a = math.sqrt(sum(x * x for x in a))
    mag_b = math.sqrt(sum(x * x for x in b))
    return dot / (mag_a * mag_b) if mag_a and mag_b else 0


def build_index(chunks):
    print("Building knowledge index...")
    index = []
    for chunk in chunks:
        index.append({"chunk": chunk, "embedding": embed_text(chunk)})
    print(f"Ready — {len(index)} knowledge chunks indexed.\n")
    return index


def retrieve(question, index, top_k=3):
    q_embed = embed_text(question)
    scored = sorted(index, key=lambda x: cosine_similarity(q_embed, x["embedding"]), reverse=True)
    return [item["chunk"] for item in scored[:top_k]]


def read_bill_photo(model, image_path):
    """Extract key fields from a bill photo. Returns a summary string."""
    image = Image.open(image_path)
    prompt = """
    Read this Indian electricity bill carefully.
    Extract and list: consumer name, bill month, due date,
    total amount due, units consumed, and any unusual charges.
    Be concise. Format as a short bullet list.
    End with one sentence about what the consumer should pay attention to.
    """
    print(f"\nReading bill photo: {image_path}...")
    response = model.generate_content([prompt, image])
    return response.text


class ConversationMemory:
    """
    Stores the full conversation history as a list of messages.

    Each message is a dict:
        {"role": "user", "content": "..."}
        {"role": "assistant", "content": "..."}

    Every time we call Gemini, we send ALL messages — not just the latest.
    This is how the AI remembers what was said before.

    This is the same pattern used by ChatGPT, Claude, and every
    production chatbot. It is simple but powerful.
    """

    def __init__(self, system_context=""):
        self.messages = []
        self.system_context = system_context  # injected into every prompt

    def add_user_message(self, text):
        self.messages.append({"role": "user", "content": text})

    def add_assistant_message(self, text):
        self.messages.append({"role": "assistant", "content": text})

    def get_full_history_text(self):
        """Format all messages as a readable conversation string."""
        lines = []
        for msg in self.messages:
            prefix = "User" if msg["role"] == "user" else "Assistant"
            lines.append(f"{prefix}: {msg['content']}")
        return "\n\n".join(lines)

    def last_n_messages(self, n=6):
        """
        Return only the last N messages to keep prompts from getting too long.
        For billing questions, last 6 messages (3 exchanges) is usually enough.
        """
        return self.messages[-n:]

    def message_count(self):
        return len(self.messages)


def generate_answer(model, memory, index, user_question):
    """
    This function is the core of Week 3.

    It combines three things:
    1. Relevant knowledge chunks (from RAG)
    2. Full conversation history (from memory)
    3. Current user question

    And sends them all together to Gemini.
    """

    # Step 1: Retrieve relevant knowledge for the current question
    relevant_chunks = retrieve(user_question, index, top_k=3)
    knowledge_context = "\n\n---\n\n".join(relevant_chunks)

    # Step 2: Format recent conversation history
    recent_history = memory.last_n_messages(n=6)
    history_text = ""
    if recent_history:
        history_lines = []
        for msg in recent_history:
            prefix = "User" if msg["role"] == "user" else "Assistant"
            history_lines.append(f"{prefix}: {msg['content']}")
        history_text = "\n".join(history_lines)

    # Step 3: Build the full prompt — this is what gets sent to Gemini
    # Notice: knowledge + history + current question all go in together
    prompt = f"""You are a helpful, friendly assistant who explains Indian 
electricity bills in simple language. You are talking to a regular household 
consumer who may not understand technical terms.

RULES:
- Answer in simple English (or Hindi if the user writes in Hindi)
- Use short sentences
- Give examples with actual numbers when helpful
- If the user asks a follow-up, use the conversation history to understand context
- If you don't know something, say so honestly
- Never make up charges or rates — use only what's in the reference information

REFERENCE INFORMATION (from electricity knowledge base):
{knowledge_context}

{f"BILL DETAILS (extracted from user's photo):{chr(10)}{memory.system_context}{chr(10)}" if memory.system_context else ""}
CONVERSATION SO FAR:
{history_text if history_text else "This is the start of the conversation."}

User's current question: {user_question}

Your answer:"""

    response = model.generate_content(prompt)
    return response.text


def print_header():
    print("\n" + "=" * 62)
    print("   ⚡ ELECTRICITY BILL EXPLAINER — Conversational Mode")
    print("=" * 62)
    print("Ask anything about your electricity bill.")
    print("I remember what we discussed — ask follow-up questions freely.")
    print("Type 'history' to see our conversation. Type 'quit' to exit.")
    print("=" * 62 + "\n")


def print_turn_number(memory):
    turn = (memory.message_count() // 2) + 1
    print(f"\n[Turn {turn}] ", end="")


def show_conversation_history(memory):
    print("\n" + "─" * 62)
    print("  CONVERSATION HISTORY")
    print("─" * 62)
    if not memory.messages:
        print("  No messages yet.")
    else:
        for i, msg in enumerate(memory.messages, 1):
            role = "You" if msg["role"] == "user" else "AI"
            # Truncate long messages for display
            content = msg["content"]
            if len(content) > 200:
                content = content[:200] + "..."
            print(f"\n  [{i}] {role}:\n  {content}")
    print("─" * 62 + "\n")


# MAIN

def main():
    # Validate
    if API_KEY == "YOUR_GEMINI_API_KEY_HERE":
        print("\nError: Please add your Gemini API key.\n")
        return

    if not os.path.exists(KNOWLEDGE_FILE):
        print(f"\nError: '{KNOWLEDGE_FILE}' not found.")
        print("Copy electricity_knowledge.txt from your Week 2 folder here.\n")
        return

    # Setup Gemini
    genai.configure(api_key=API_KEY)
    model = genai.GenerativeModel("gemini-2.5-flash")

    # Build RAG index
    chunks = load_and_chunk(KNOWLEDGE_FILE)
    index = build_index(chunks)

    # read a bill photo if provided 
    bill_summary = ""
    if len(sys.argv) > 1:
        image_path = sys.argv[1]
        if os.path.exists(image_path):
            bill_summary = read_bill_photo(model, image_path)
            print("\n📋 Bill Summary:")
            print("─" * 62)
            print(bill_summary)
            print("─" * 62)
        else:
            print(f"Warning: '{image_path}' not found. Starting in chat-only mode.")

    # ── Initialise memory # so the AI knows about this specific bill throughout the conversation
    memory = ConversationMemory(system_context=bill_summary)

    print_header()

    # ── Opening message from the AI ───────────────────────────────────────────
    if bill_summary:
        opening = (
            "I've read your electricity bill. I can see the key details above. "
            "What would you like to understand about it? You can ask me about "
            "any charge, why the amount is what it is, or anything else."
        )
    else:
        opening = (
            "Hello! I can explain any part of your Indian electricity bill. "
            "You can ask me about charges, slab rates, due dates, arrears — "
            "anything. What would you like to know?"
        )

    print(f"AI: {opening}\n")
    memory.add_assistant_message(opening)

    # ── Main conversation loop ────────────────────────────────────────────────
    while True:
        print_turn_number(memory)
        try:
            user_input = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\n\nGoodbye! Keep building! 🚀\n")
            break

        # Handle special commands
        if not user_input:
            continue

        if user_input.lower() in ("quit", "exit", "q", "bye"):
            print("\nAI: Goodbye! Hope I helped clarify your bill. 😊\n")
            break

        if user_input.lower() == "history":
            show_conversation_history(memory)
            continue

        if user_input.lower() == "clear":
            memory = ConversationMemory(system_context=bill_summary)
            print("\nAI: Conversation cleared. Starting fresh!\n")
            continue

        # Add user message to memory BEFORE generating answer
        memory.add_user_message(user_input)

        print("\nAI: ", end="", flush=True)

        # Generate answer using RAG + memory
        answer = generate_answer(model, memory, index, user_input)

        print(answer)

        # Add AI answer to memory so it's available next turn
        memory.add_assistant_message(answer)


if __name__ == "__main__":
    main()
