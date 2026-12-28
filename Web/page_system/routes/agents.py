"""Routes for agent pages. The browser calls step until there is an answer or something to approve."""

from urllib.parse import unquote

from flask import Blueprint, current_app, jsonify, request
from flask_security import current_user, login_required

from Web.database import db
from Web.page_system import agent_history, agent_log, agents, assistant_run, page_assistant
from Web.page_system.access import check_page_access
from Web.page_system.routes.configuration.config import _assistant_run

agents_bp = Blueprint("agents", __name__)


def _body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _agent_page(page_name):
    access, error = check_page_access(unquote(page_name))
    if error:
        return None, error
    if access["page"].type.lower() != "agent":
        return None, (jsonify(error="Expected an agent page"), 400)
    if agents.validate(access["config"]):
        return None, (jsonify(error="This agent's settings are not valid. Ask an administrator to check the page."), 400)
    return access, None


def _asked(body):
    """What started this run: a message, or the user's decision on a change."""
    messages, decisions = body.get("messages"), body.get("decisions")
    last = messages[-1] if isinstance(messages, list) and messages and isinstance(messages[-1], dict) else {}
    if last.get("role") == "user":
        return last.get("text")
    decided = decisions[-1] if isinstance(decisions, list) and decisions and isinstance(decisions[-1], dict) else {}
    asked = decided.get("asked") if isinstance(decided.get("asked"), dict) else {}
    return f"[{decided['decision']}] {asked.get('action', '')}" if decided.get("decision") else None


def _chain(body, name):
    """The agents that led to this one, first to last, and the first one's settings.

    The browser sends the names, so check that each is an agent this user can open and may ask the next.
    """
    chain, first = body.get("chain") or [], None
    if not isinstance(chain, list) or len(chain) > agents.MAX_CHAIN or not all(isinstance(n, str) for n in chain):
        raise ValueError("Unknown conversation.")
    for asker, asked in zip(chain, [*chain[1:], name]):
        access, error = _agent_page(asker)
        allowed = access["config"]["agent"].get("can_ask") if not error else False
        if not (allowed is True or isinstance(allowed, list) and asked in allowed):
            raise ValueError("Unknown conversation.")
        first = first or access["config"]
    return chain, first


@agents_bp.route("/gui/page/<page_name>/agent/step", methods=["POST"])
@login_required
def agent_step(page_name):
    access, error = _agent_page(page_name)
    if error:
        return error
    name, config, body = access["page"].name, access["config"], _body()
    user_id = current_user.id
    try:
        chain, first = _chain(body, name)
        # Agents asked along the way share the run, and so the limit, of the agent the user is talking to.
        run = _assistant_run(body, (first or config)["agent"].get("token_limit"))
        conversation = agent_log.conversation_id(body.get("conversationId"))
    except ValueError:
        return jsonify(error="Reload the page before continuing."), 409
    with agents.use_agent(name, config, chain):
        row = agent_log.start(
            "STEP", name, user_id, conversation, body["runId"], str(agents.model_for(body))[:100], _asked(body),
            chain[-1] if chain else None,
        )
        used = run.used

        def failed(message, status):
            agent_log.finish(row, "FAILED", error=message, tokens=run.used - used)
            return jsonify(error=message), status

        try:
            with assistant_run.use(run):
                answer = agents.step(body, current_user)
        except assistant_run.RunLimitReached:
            return failed(
                f"This request reached its limit of {run.limit:,} tokens. Ask for something smaller, or ask an "
                f"administrator to raise {assistant_run.SETTING} on the Parameters page.", 429,
            )
        except page_assistant.ProviderError as exc:
            return failed(str(exc), 503)
        except ValueError as exc:
            return failed(str(exc)[:500], 400)
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Agent %s could not finish a step", name)
            return failed("Something went wrong in the application. Nothing was changed.", 500)
    calls = answer.pop("calls")
    status = "WAITING" if answer["approval"] else "ASKED" if answer["asking"] else "ANSWERED" if answer["done"] else "CONTINUED"
    agent_log.finish(row, status, reply=answer["reply"], calls=calls, tokens=run.used - used)
    return jsonify({**answer, "run": run.summary()})


@agents_bp.route("/gui/page/<page_name>/agent/commit", methods=["POST"])
@login_required
def agent_commit(page_name):
    """Carry out one change the user has just approved."""
    access, error = _agent_page(page_name)
    if error:
        return error
    name, body = access["page"].name, _body()
    try:
        conversation = agent_log.conversation_id(body.get("conversationId"))
    except ValueError:
        return jsonify(error="Reload the page before continuing."), 409
    row = agent_log.start("CHANGE", name, current_user.id, conversation,
                          request=str(body.get("action") or "")[:200] + (" (always allowed in this chat)" if body.get("always") is True else ""))
    try:
        with agents.use_agent(name, access["config"]):
            result = agents.commit(body.get("token"), current_user)
    except agents.ApprovalError as exc:
        agent_log.finish(row, "REFUSED", error=str(exc))
        return jsonify(error=str(exc)), 409
    except Exception:
        # The change may already have been made, so never invite a blind retry.
        db.session.rollback()
        current_app.logger.exception("Agent %s could not confirm an approved change", name)
        agent_log.finish(row, "UNKNOWN", error="The result is not known. Check the record.")
        return jsonify(error="The result is not known. Check the record before trying again."), 500
    message = "Shown to the user only." if result.get("private") else result["message"]
    agent_log.finish(row, "DONE" if result["done"] else "REFUSED", reply=message,
                     calls=[{"name": "request", "query": result.pop("request_id", None), "result": None}])
    return jsonify(result)


@agents_bp.route("/gui/page/<page_name>/agent/conversations")
@login_required
def agent_conversations(page_name):
    access, error = _agent_page(page_name)
    if error:
        return error
    response = jsonify(conversations=agent_history.listed(access["page"].name, current_user.id))
    response.cache_control.no_store = True
    return response


@agents_bp.route("/gui/page/<page_name>/agent/conversations/<conversation>", methods=["GET", "PUT", "DELETE"])
@login_required
def agent_conversation(page_name, conversation):
    """One of the signed-in user's own conversations with this agent."""
    access, error = _agent_page(page_name)
    if error:
        return error
    mine = (access["page"].name, current_user.id)
    try:
        agent_log.conversation_id(conversation)
        if request.method == "PUT":
            return jsonify(saved=agent_history.save(conversation, *mine, _body()))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    if request.method == "DELETE":
        agent_history.remove(conversation, *mine)
        return jsonify(status="ok")
    state = agent_history.load(conversation, *mine)
    if state is None:
        return jsonify(error="This conversation is no longer saved."), 404
    response = jsonify(state=state)
    response.cache_control.no_store = True
    return response
