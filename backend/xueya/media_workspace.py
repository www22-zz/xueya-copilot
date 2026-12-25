"""G5: durable segment jobs over the existing platform, speech ports and evidence."""
import asyncio
import base64
import io
import json
import math
import subprocess
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

from fastapi.responses import JSONResponse, Response
from backend.agent.media_audio import MAX_ORIGINAL, VOICES, assemble_wav, make_script, split_wav, srt_timestamp, validate_script, wav_info
from backend.core import DomainError, clone, fingerprint, now_iso
from .common import AppError, identifier, require
from .rag_api import borrowed_api_permit
from .video_study import (MAX_CALLS as VIDEO_MAX_CALLS, MAX_DURATION_MS, MAX_VIDEO_BYTES, MODEL as VIDEO_MODEL,
                          TASKS as VIDEO_TASKS, credentials as video_credentials, media_tools, prepare_video,
                          synthesis_messages, transcript_markdown, validate_video)

AUDIO_ORIGINAL_MIMES = (
    'audio/mpeg', 'audio/mp3', 'audio/mp4', 'audio/x-m4a', 'audio/m4a', 'audio/mp4a-latm',
    'audio/aac', 'audio/x-aac', 'audio/flac', 'audio/x-flac', 'audio/ogg', 'audio/webm',
    'video/webm', 'video/mp4', 'audio/wav', 'audio/x-wav', 'application/octet-stream',
)


def transcode_audio_to_wav(path):
    ffmpeg, _ = media_tools()
    require(bool(ffmpeg), 'AUDIO_TRANSCODER_NOT_CONFIGURED')
    with tempfile.TemporaryDirectory(prefix='xueya-audio-wav-') as folder:
        wav_path = Path(folder) / 'converted.wav'
        try:
            subprocess.run(
                [ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file',
                 '-i', str(path), '-vn', '-map', '0:a:0', '-t', '3600.1',
                 '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(wav_path)],
                capture_output=True, check=True, timeout=120,
            )
        except subprocess.TimeoutExpired:
            raise AppError('AUDIO_TRANSCODE_TIMEOUT') from None
        except (subprocess.CalledProcessError, OSError):
            raise AppError('AUDIO_TRANSCODE_FAILED') from None
        raw = wav_path.read_bytes()
    info = wav_info(raw)
    require(0 < info['durationMs'] <= 3600000, 'AUDIO_TOO_LONG')
    return raw, info


class MediaWorkspace:
    def __init__(self, host):
        self.h, self.p = host, host.p
        self.p.jobs.register('media-segment-prepare', self.prepare)
        self.p.jobs.register('media-segment-api', self.execute)
        for course in self.p.repo.courses(self.p.scope_user_id):
            if course['archived']:
                continue
            for row in self.h.repo.all(course['id']):
                if row['kind'] == 'media-run' and row['content']['status'] in ('running', 'queued'):
                    self.save(course['id'], row['id'], 'media-run', {**row['content'], 'status': 'unknown', 'error': 'INTERRUPTED_REQUIRES_REVIEW'})

    def identity(self, course=None, mode=None, video_task=None):
        c = self.h.app.state.config
        if mode == 'video-summary':
            summarizer = self.h.pages.video_summarizer(course)
            video_identity = getattr(summarizer, 'identity', 'video-study-v2')
            if video_task == 'visuals':
                return video_identity
            return fingerprint([video_identity, c.base_url, c.model, fingerprint(c.api_key), c.asr_model,
                                c.audio_base_url, fingerprint(c.audio_api_key)])
        return fingerprint([c.base_url, c.model, fingerprint(c.api_key), 'asr-tts-g5-v1'])

    def save(self, course, key, kind, content):
        old = self.p.repo.read(self.p.scope(course), 'artifact', self.h.repo.key(key))
        require(not old or old['value']['kind'] == kind, 'ARTIFACT_KIND_CONFLICT')
        row = {'id': key, 'courseId': course, 'kind': kind, 'revision': (old['value']['revision'] if old else 0)+1,
               'content': clone(content), 'updatedAt': now_iso()}
        self.p.repo.put(self.p.scope(course), 'artifact', self.h.repo.key(key), row, old['version'] if old else 0)
        return row

    def _delete_artifact(self, course, key):
        scope = self.p.scope(course)
        entity_id = self.h.repo.key(key)
        current = self.p.repo.read(scope, 'artifact', entity_id)
        if not current:
            return False
        self.p.repo.put(scope, 'artifact', entity_id, current['value'], current['version'], deleted=True)
        return True

    def _linked_documents(self, scope, *, media_ids=None, run_ids=None):
        mids = set(media_ids or ())
        rids = set(run_ids or ())
        linked_doc_ids = set()
        if mids:
            for art in self.p.repo.all(scope, 'artifact'):
                if art.get('kind') == 'library-media-link' and art.get('mediaId') in mids and art.get('documentId'):
                    linked_doc_ids.add(art['documentId'])
        matched = []
        for doc in self.p.repo.all(scope, 'document'):
            if doc.get('deleted'):
                continue
            origin = doc.get('origin') or {}
            if (doc['id'] in linked_doc_ids
                    or (mids and (origin.get('mediaId') in mids or origin.get('processingMediaId') in mids))
                    or (rids and origin.get('runId') in rids)):
                matched.append(doc)
        return matched

    def _cancel_run_job(self, run_content):
        job_id = run_content.get('jobId')
        if job_id and run_content.get('status') in ('queued', 'running'):
            try:
                self.p.jobs.cancel(job_id, self.p.scope_user_id)
            except Exception:
                pass

    async def convert_audio(self, course, value):
        original = await self.media(course, value.get('mediaId'), value.get('mediaVersion'))
        c = original['content']
        require(c.get('kind') == 'audio', 'INVALID_MEDIA')
        existing_proc = c.get('processingMediaId')
        if existing_proc:
            proc_row = await self.h.repo.get(course, 'media:' + str(existing_proc))
            if proc_row and proc_row.get('kind') == 'media':
                return proc_row
        raw, info = await asyncio.to_thread(transcode_audio_to_wav, self.p.files.path(c['fileHash']))
        stored = await asyncio.to_thread(self.p.files.put, raw)
        key = str(uuid4())
        base_name = str(c.get('name') or '课堂录音').rsplit('.', 1)[0][:150] + '.wav'
        with self.p.db.transaction():
            latest = await self.media(course, c['id'], original['revision'])
            next_version = latest['revision'] + 1
            self.save(course, latest['id'], 'media', {
                **latest['content'], 'version': str(next_version), 'pendingConversion': False,
                'processingMediaId': key, 'durationMs': info['durationMs'],
                'startMs': 0, 'endMs': info['durationMs'], 'timelineOrigin': 'ffmpeg-decoded-pcm',
            })
            result = self.save(course, 'media:' + key, 'media', {
                'id': key, 'courseId': course, 'version': '1', 'kind': 'audio', 'mime': 'audio/wav',
                'name': base_name, 'fileHash': stored['hash'],
                'durationMs': info['durationMs'], 'startMs': 0, 'endMs': info['durationMs'],
                'timelineOrigin': 'ffmpeg-decoded-pcm',
                'originalMediaId': latest['content']['id'], 'originalMediaVersion': next_version,
            })
        return result

    async def delete_media(self, course, value):
        raw_id = value.get('id')
        require(isinstance(raw_id, str) and raw_id.strip(), 'MEDIA_ITEM_NOT_FOUND')
        lookup_key = raw_id if raw_id.startswith('media:') else 'media:' + raw_id
        target = await self.get(course, lookup_key, 'media')
        original = await self.original(course, target)
        orig_id = original['content']['id']
        rows = self.h.repo.all(course)
        media_rows = [r for r in rows if r['kind'] == 'media']
        related_media = {}
        def add_media(row):
            if row and row['id'] not in related_media:
                related_media[row['id']] = row
        add_media(original)
        add_media(target)
        for row in media_rows:
            mc = row['content']
            if mc.get('originalMediaId') == orig_id or mc.get('id') == original['content'].get('processingMediaId'):
                add_media(row)
        frame_ids = {f.get('id') for r in list(related_media.values()) for f in (r['content'].get('frames') or []) if isinstance(f, dict) and f.get('id')}
        for row in media_rows:
            if row['content'].get('id') in frame_ids:
                add_media(row)
        related_media_ids = {r['content']['id'] for r in related_media.values()}
        related_runs = [r for r in rows if r['kind'] == 'media-run' and r['content'].get('mediaId') in related_media_ids]
        related_run_ids = {r['id'] for r in related_runs}
        for run in related_runs:
            self._cancel_run_job(run['content'])
        scope = self.p.scope(course)
        linked_docs = self._linked_documents(scope, media_ids=related_media_ids, run_ids=related_run_ids)
        deleted_doc_ids = []
        for doc in linked_docs:
            self.h.app.state.rag.remove(scope, doc['id'], doc['version'])
            deleted_doc_ids.append(doc['id'])
        with self.p.db.transaction():
            for art in self.p.repo.all(scope, 'artifact'):
                if art.get('kind') == 'library-media-link' and art.get('mediaId') in related_media_ids:
                    self.p.repo.put(scope, 'artifact', art['id'], art, art['version'], deleted=True)
            for run in related_runs:
                self._delete_artifact(course, run['id'])
            for row in related_media.values():
                self._delete_artifact(course, row['id'])
        return {
            'deletedMediaIds': sorted(related_media_ids),
            'deletedRunIds': sorted(related_run_ids),
            'deletedDocumentIds': deleted_doc_ids,
        }

    async def delete_runs(self, course, value):
        ids = value.get('ids')
        if ids is None:
            single = value.get('id')
            require(isinstance(single, str) and single.strip(), 'MEDIA_ITEM_NOT_FOUND')
            ids = [single]
        require(isinstance(ids, list) and 0 < len(ids) <= 200 and all(isinstance(item, str) and item.strip() for item in ids), 'INVALID_RUN_IDS')
        delete_docs = value.get('deleteDocuments', True) is not False
        unique_ids = list(dict.fromkeys(ids))
        runs = []
        for run_id in unique_ids:
            row = await self.h.repo.get(course, run_id)
            if row and row.get('kind') == 'media-run':
                runs.append(row)
        require(bool(runs), 'MEDIA_ITEM_NOT_FOUND')
        for run in runs:
            self._cancel_run_job(run['content'])
        run_ids = {r['id'] for r in runs}
        scope = self.p.scope(course)
        deleted_doc_ids = []
        if delete_docs:
            for doc in self._linked_documents(scope, run_ids=run_ids):
                self.h.app.state.rag.remove(scope, doc['id'], doc['version'])
                deleted_doc_ids.append(doc['id'])
        with self.p.db.transaction():
            for run in runs:
                self._delete_artifact(course, run['id'])
        return {'deletedRunIds': [r['id'] for r in runs], 'deletedDocumentIds': deleted_doc_ids}

    async def get(self, course, key, kind=None):
        identifier(key)
        row = await self.h.repo.get(course, key)
        require(row and (kind is None or row['kind'] == kind), 'MEDIA_ITEM_NOT_FOUND')
        return row

    async def media(self, course, key, version):
        row = await self.get(course, 'media:'+str(key), 'media')
        require(str(row['revision']) == str(version), 'MEDIA_VERSION_CONFLICT')
        if row['content'].get('originalMediaId'):
            original = await self.get(course, 'media:'+row['content']['originalMediaId'], 'media')
            require(original['revision'] == row['content']['originalMediaVersion'], 'MEDIA_VERSION_CONFLICT')
        return row

    async def original(self, course, media):
        c = media['content']
        return await self.media(course, c['originalMediaId'], c['originalMediaVersion']) if c.get('originalMediaId') else media

    async def checked_script(self, course, key, revision):
        row = await self.get(course, key, 'review-script')
        require(row['revision'] == revision, 'ARTIFACT_CONFLICT')
        sources = await self.h.sources({'courseId': course}, generation=False)
        validate_script(row['content'], sources)
        for parent in row['content'].get('parents', []):
            current = await self.get(course, parent['id'])
            require(current['revision'] == parent['revision'], 'STALE_SCRIPT_PARENT')
        return row

    def enqueue(self, course, key, run, resource='api', prepare=False):
        job = self.p.jobs.submit(self.p.scope_user_id, {'type': 'media-segment-prepare' if prepare else 'media-segment-api',
            'courseId': course, 'resource': resource, 'maxAttempts': 1,
            'idempotencyKey': key+':'+str(run.get('step', 0)), 'input': {'runId': key, 'step': run.get('step', 0)}})
        run['jobId'] = job['id']; run['jobIds'] = run.get('jobIds', [])+[job['id']]
        self.save(course, key, 'media-run', run)
        return job

    async def start(self, course, value, mode):
        operation = identifier(value.get('operationId'))
        key = 'g5-run-'+fingerprint([course, operation])[:36]
        request_hash = fingerprint([mode, value])
        existing = await self.h.repo.get(course, key)
        if existing:
            require(existing['kind'] == 'media-run' and existing['content'].get('requestHash') == request_hash, 'IDEMPOTENCY_CONFLICT')
            return existing
        require(value.get('confirmed') is True, 'CONFIRMATION_REQUIRED')
        run = {'mode': mode, 'status': 'queued', 'step': 0, 'requestHash': request_hash,
               'items': [], 'createdAt': now_iso(), 'masteryUpdated': False}
        old = None
        if value.get('resumeId'):
            previous = await self.get(course, value['resumeId'], 'media-run')
            old = previous['content']
            require(old['mode'] == mode and old['status'] in ('unknown', 'cancelled', 'failed')
                    and value.get('reviewedUnknown') is True, 'UNKNOWN_OUTCOME_REQUIRES_REVIEW')
            require(old['configurationIdentity'] == self.identity(course, mode, old.get('videoTask')), 'CONFIGURATION_CHANGED_START_NEW')
            run.update({k: clone(old[k]) for k in ('items', 'mediaId', 'mediaVersion', 'scriptId', 'scriptRevision', 'voices', 'videoStages') if k in old})
            run['resumeOf'] = previous['id']
        if mode in ('prepare', 'transcribe', 'video', 'video-summary'):
            if old:
                media = await self.media(course, run['mediaId'], run['mediaVersion'])
            else:
                media = await self.media(course, value.get('mediaId'), value.get('mediaVersion'))
                run.update(mediaId=media['content']['id'], mediaVersion=media['revision'])
            require(media['content']['kind'] == ('video' if mode in ('video', 'video-summary') else 'audio'), 'INVALID_MEDIA_KIND')
            if mode == 'prepare':
                require(media['content']['mime'] == 'audio/wav', 'PCM_WAV_REQUIRED')
                require(type(value.get('seconds', 120)) is int and 30 <= value.get('seconds', 120) <= 180, 'INVALID_SEGMENT_SECONDS')
                run['seconds'] = value.get('seconds', 120)
            elif not old:
                if mode == 'transcribe':
                    prepared = await self.get(course, value.get('preparedId'), 'media-run')
                    c = prepared['content']
                    require(c['mode'] == 'prepare' and c['status'] == 'completed' and c['mediaId'] == run['mediaId'] and c['mediaVersion'] == run['mediaVersion'], 'AUDIO_NOT_PREPARED')
                    run['items'] = clone(c['items'])
                elif mode == 'video-summary':
                    task = value.get('task', 'summary')
                    focus = value.get('focus', value.get('question', ''))
                    require(isinstance(task, str) and task in VIDEO_TASKS and isinstance(focus, str)
                            and len(focus) <= 600, 'INVALID_VIDEO_STUDY_TASK')
                    require(task != 'qa' or focus.strip(), 'VIDEO_QUESTION_REQUIRED')
                    target = self.p.files.path(media['content']['fileHash'])
                    require(target.is_file(), 'ORIGINAL_NOT_FOUND')
                    size = target.stat().st_size
                    require(0 < size <= MAX_VIDEO_BYTES, 'VIDEO_TOO_LARGE_FOR_NATIVE')
                    coverage = 'full-video-visual' if task == 'visuals' else 'full-video-visual-and-asr'
                    run.update(question=focus.strip(), videoTask=task, coverage=coverage, videoModel=VIDEO_MODEL)
                    run['items'] = [{'id': 'summary-0', 'startMs': 0, 'endMs': int(media['content'].get('durationMs') or 0), 'done': False}]
                else:
                    require(media['content'].get('frames'), 'VIDEO_FRAMES_REQUIRED')
                    run['items'] = clone(media['content']['frames'])
                    run['coverage'] = 'sampled-frames-only'
                    run['question'] = str(value.get('question') or '描述可见内容，区分观察、不确定与推断。')[:2000]
            if mode in ('video', 'video-summary') and old:
                run['question'] = old.get('question', ''); run['coverage'] = old.get('coverage', '')
                if old.get('videoModel'):
                    run['videoModel'] = old['videoModel']
                if mode == 'video-summary':
                    run['videoTask'] = old.get('videoTask', 'summary')
        if mode == 'synthesize':
            script = await self.checked_script(course, run.get('scriptId', value.get('scriptId')), run.get('scriptRevision', value.get('scriptRevision')))
            voices = run.get('voices') or value.get('voices') or {'A': '冰糖', 'B': '苏打'}
            require(isinstance(voices, dict) and set(voices) == {'A', 'B'} and all(v in VOICES for v in voices.values()), 'INVALID_VOICE')
            run.update(scriptId=script['id'], scriptRevision=script['revision'], voices=voices)
            if not old:
                run['items'] = clone(script['content']['segments'])
        if mode != 'prepare':
            require(value.get('allowApi') is True, 'API_CONFIRMATION_REQUIRED')
            if mode == 'video-summary':
                _, _, reason = video_credentials(self.h.app.state.config)
                require(self.h.pages.video_summarizer(course), reason or 'VIDEO_PROVIDER_NOT_CONFIGURED')
                require(all(media_tools()), 'VIDEO_DECODER_NOT_CONFIGURED')
                if run['videoTask'] != 'visuals':
                    require(self.h.pages.media(course).asr and self.h.app.state.config.api_key, 'VIDEO_AUDIO_PIPELINE_NOT_CONFIGURED')
            else:
                service = self.h.pages.media(course)
                require(getattr(service, 'tts' if mode == 'synthesize' else 'asr' if mode == 'transcribe' else 'image_model', None), 'MEDIA_PROVIDER_NOT_CONFIGURED')
            # Reuse only same-configuration/same-text/voice audio; never a new script revision key.
            if mode == 'synthesize':
                for part in run['items']:
                    if part['kind'] == 'pause':
                        part['done'] = True; continue
                    part['cacheKey'] = fingerprint([course, self.identity(), part['text'], voices[part['speaker']]])
                    cached = await self.h.checkpoints.get(course, 'g5-tts:'+part['cacheKey'])
                    if cached:
                        self.p.files.read(cached['audioHash'])
                        part.update(cached, done=True, reused=True)
            pending = sum(not part.get('done') and part.get('kind') != 'pause' for part in run['items'])
            if mode == 'video-summary' and run.get('videoStages'):
                pending = sum(not stage.get('done') for stage in run['videoStages'])
            require(type(value.get('maxCalls')) is int and pending <= value['maxCalls'] <= 120, 'API_CALL_BUDGET_REQUIRED')
            require(mode != 'video-summary' or value['maxCalls'] <= VIDEO_MAX_CALLS, 'API_CALL_BUDGET_REQUIRED')
            run['maxCalls'] = value['maxCalls']; run['calls'] = 0
        run['configurationIdentity'] = self.identity(course, mode, run.get('videoTask'))
        use_cpu = mode == 'prepare' or (mode == 'video-summary' and not run.get('videoStages')) or all(p.get('done') for p in run['items'])
        with self.p.db.transaction():
            self.enqueue(course, key, run, 'cpu' if use_cpu else 'api', mode == 'prepare')
        return await self.get(course, key)

    async def prepare(self, scope, args, *, progress, checkpoint, commit):
        try:
            return await self._prepare(scope, args, progress=progress, checkpoint=checkpoint, commit=commit)
        except (Exception, asyncio.CancelledError) as error:
            row = await self.get(scope.course_id, args['runId'], 'media-run')
            self.save(scope.course_id, row['id'], 'media-run', {**row['content'],
                'status': 'cancelled' if isinstance(error, asyncio.CancelledError) else 'failed', 'error': getattr(error, 'code', 'MEDIA_PREPARE_FAILED')})
            raise

    async def _prepare(self, scope, args, *, progress, checkpoint, commit):
        row = await self.get(scope.course_id, args['runId'], 'media-run'); run = clone(row['content'])
        require(run['mode'] == 'prepare' and run['status'] == 'queued', 'NOT_SENT')
        media = await self.media(scope.course_id, run['mediaId'], run['mediaVersion'])
        raw = await asyncio.to_thread(self.p.files.read, media['content']['fileHash'])
        info, parts = await asyncio.to_thread(split_wav, raw, run['seconds'])
        for i, part in enumerate(parts):
            original = await asyncio.to_thread(self.p.files.put, part.pop('bytes'))
            part.update(audioHash=original['hash'], mime='audio/wav', id='clip-'+str(i))
            progress({'percent': round((i+1)*100/len(parts)), 'completed': i+1, 'total': len(parts), 'label': '按真实采样边界分段'})
        await self.media(scope.course_id, run['mediaId'], run['mediaVersion'])
        run.update(status='completed', items=parts, audioInfo=info)
        commit(lambda: self.save(scope.course_id, row['id'], 'media-run', run))
        checkpoint({'runId': row['id'], 'completed': len(parts)})
        return {'runId': row['id'], 'completed': len(parts)}

    async def execute(self, scope, args, *, progress, checkpoint, commit):
        course = scope.course_id
        row = await self.get(course, args['runId'], 'media-run'); run = clone(row['content'])
        job = self.p.jobs.get(run['jobId'], scope.user_id)
        require(job and job['attempts'] == 1 and run['step'] == args['step'] and run['status'] in ('queued', 'running'), 'NOT_SENT')
        try:
            require(run['configurationIdentity'] == self.identity(course, run['mode'], run.get('videoTask')), 'NOT_SENT')
            if run['mode'] == 'video-summary':
                return await self.execute_video(scope, row, run, job, progress, checkpoint, commit)
            if run['mode'] == 'synthesize':
                await self.checked_script(course, run['scriptId'], run['scriptRevision'])
            else:
                await self.media(course, run['mediaId'], run['mediaVersion'])
            run['status'] = 'running'; self.save(course, row['id'], 'media-run', run)
            part = next((p for p in run['items'] if not p.get('done')), None)
            if part:
                require(job['resource'] == 'api' and run['calls'] < run['maxCalls'], 'NOT_SENT')
                service = self.h.pages.media(course)
                # One provider request per queue job stays below the shared host timeout.
                with borrowed_api_permit(self.p):
                    if run['mode'] == 'transcribe':
                        audio = 'data:audio/wav;base64,'+base64.b64encode(self.p.files.read(part['audioHash'])).decode()
                        result = await service.asr.transcribe({'audio': audio})
                        require(isinstance(result.get('text'), str) and len(result['text']) <= 20000, 'INVALID_TRANSCRIPTION')
                        part.update(text=result['text'], originalText=result['text'], reviewed=False, timestampPrecision='segment')
                    elif run['mode'] == 'video':
                        result = await service.image_question({'courseId': course, 'id': part['id'], 'version': part['version'], 'question': run['question']})
                        part.update(analysis=result, text='\n'.join(result['observations']), originalText='\n'.join(result['observations']), reviewed=False)
                    else:
                        result = await service.tts.synthesize({'text': part['text'], 'voice': run['voices'][part['speaker']]})
                        require(isinstance(result.get('data'), str) and len(result['data']) <= 14_000_000, 'INVALID_SPEECH_RESPONSE')
                        try:
                            raw = base64.b64decode(result['data'], validate=True)
                        except ValueError as error:
                            raise AppError('INVALID_SPEECH_RESPONSE') from error
                        info = wav_info(raw); file = self.p.files.put(raw)
                        part.update(audioHash=file['hash'], durationMs=info['durationMs'], synthetic=True)
                        await self.h.checkpoints.put(course, 'g5-tts:'+part['cacheKey'], {'audioHash': file['hash'], 'durationMs': info['durationMs'], 'synthetic': True})
                run['calls'] += 1; part['done'] = True
            # Do not publish late results if the original or script changed during inference.
            if run['mode'] == 'synthesize':
                await self.checked_script(course, run['scriptId'], run['scriptRevision'])
            else:
                await self.media(course, run['mediaId'], run['mediaVersion'])
            done = sum(bool(p.get('done')) for p in run['items'])
            progress({'percent': round(100*done/len(run['items'])), 'completed': done, 'total': len(run['items']), 'label': '已逐段保存，未完成段不会自动重试'})
            checkpoint({'runId': row['id'], 'completed': done})
            def finish():
                run.update(status='completed' if done == len(run['items']) else 'queued', step=run['step']+1)
                if run['status'] == 'completed':
                    self.save(course, row['id'], 'media-run', run)
                else:
                    self.enqueue(course, row['id'], run)
            commit(finish)
            return {'runId': row['id'], 'completed': done, 'status': run['status']}
        except (Exception, asyncio.CancelledError) as error:
            code = getattr(error, 'code', 'VIDEO_PROVIDER_TIMEOUT' if isinstance(error, TimeoutError) and run['mode'] == 'video-summary'
                           else 'MEDIA_PROVIDER_OUTCOME_UNKNOWN')
            status = 'failed' if code == 'NOT_SENT' else 'unknown'
            if run['mode'] == 'video-summary' and not isinstance(error, asyncio.CancelledError):
                status = 'unknown' if code in ('VIDEO_PROVIDER_TIMEOUT', 'VIDEO_PROVIDER_NETWORK_ERROR', 'VIDEO_PROVIDER_FAILED',
                                               'AI_TIMEOUT', 'AI_UNAVAILABLE', 'AI_CONNECTION_FAILED', 'MEDIA_PROVIDER_OUTCOME_UNKNOWN') else 'failed'
            current = await self.get(course, row['id'], 'media-run')
            if current['content']['jobId'] == run['jobId'] and current['content']['status'] not in ('cancelled', 'unknown'):
                details = getattr(error, 'details', None) or {}
                upstream_status = details.get('status') if isinstance(details, dict) else None
                run.update(status=status, error=code)
                if type(upstream_status) is int and 100 <= upstream_status <= 599:
                    run['errorStatus'] = upstream_status
                else:
                    run.pop('errorStatus', None)
                self.save(course, row['id'], 'media-run', run)
            raise

    async def execute_video(self, scope, row, run, job, progress, checkpoint, commit):
        course, key = scope.course_id, row['id']
        media = (await self.media(course, run['mediaId'], run['mediaVersion']))['content']
        run['status'] = 'running'
        stages = run.get('videoStages')
        if stages is None:
            require(job['resource'] == 'cpu', 'NOT_SENT')
            run['videoProgress'] = '校验视频文件与准备音轨'
            self.save(course, key, 'media-run', run)
            digest = media['fileHash']
            original = await asyncio.to_thread(self.p.files.read, digest)
            await asyncio.to_thread(validate_video, original, media['mime'])
            with_audio = run['videoTask'] != 'visuals'
            duration, clips = await asyncio.to_thread(prepare_video, self.p.files.path(digest), media['mime'], audio=with_audio)
            stages = [{'kind': 'visuals'}]
            for clip in clips:
                stored = await asyncio.to_thread(self.p.files.put, clip.pop('bytes'))
                stages.append({'kind': 'asr', 'audioHash': stored['hash'], **clip})
            if with_audio:
                stages.append({'kind': 'synthesis'})
            require(len(stages) <= run['maxCalls'], 'API_CALL_BUDGET_REQUIRED')
            run['items'][0]['endMs'] = duration or run['items'][0]['endMs']
            run['videoStages'] = stages
        else:
            require(job['resource'] == 'api' and run['calls'] < run['maxCalls'], 'NOT_SENT')
            stage = next(part for part in stages if not part.get('done'))
            kind = stage['kind']
            run['videoProgress'] = {'visuals': 'Kimi 正在研读视频画面', 'asr': 'MiMo 正在转写音轨',
                                    'synthesis': 'DeepSeek 正在整理画面与转写'}[kind]
            self.save(course, key, 'media-run', run)
            with borrowed_api_permit(self.p):
                if kind == 'visuals':
                    summarizer = self.h.pages.video_summarizer(course)
                    require(summarizer, 'VIDEO_PROVIDER_NOT_CONFIGURED')
                    original = await asyncio.to_thread(self.p.files.read, media['fileHash'])
                    focus = run['question'] if run['videoTask'] == 'visuals' else ''
                    result = await summarizer.summarize(video=original, mime=media['mime'], task='visuals', focus=focus, title=media['name'])
                    text, model = result.get('text'), result.get('model') or VIDEO_MODEL
                elif kind == 'asr':
                    service = self.h.pages.media(course)
                    require(service.asr, 'VIDEO_AUDIO_PIPELINE_NOT_CONFIGURED')
                    raw = await asyncio.to_thread(self.p.files.read, stage['audioHash'])
                    result = await service.asr.transcribe({'audio': 'data:audio/wav;base64,'+base64.b64encode(raw).decode('ascii')})
                    text, model = result.get('text'), self.h.app.state.config.asr_model
                else:
                    require(any(part.get('text') for part in stages if part['kind'] == 'asr'), 'VIDEO_NO_SPEECH_RECOGNIZED')
                    provider = self.h.app.state.provider
                    config = self.h.app.state.config
                    options = {'thinking': {'type': 'disabled'}} if config.model.startswith('deepseek-') else {}
                    result = await provider.generate(synthesis_messages(run), scope=scope, timeout=65,
                                                     max_output_tokens=min(4096, config.max_output_tokens), **options)
                    text, model = result.get('content'), result.get('model') or self.h.app.state.config.model
            require(isinstance(text, str) and len(text) <= (20000 if kind == 'asr' else 40000)
                    and (kind == 'asr' or text.strip()), 'VIDEO_INVALID_RESPONSE')
            stage.update(done=True, text=text.strip(), model=model)
            run['calls'] += 1
        await self.media(course, run['mediaId'], run['mediaVersion'])
        completed = sum(bool(stage.get('done')) for stage in stages)
        finished = completed == len(stages)
        label = '视频研读已完成' if finished else '已保存阶段结果，等待处理下一阶段'
        run.update(status='completed' if finished else 'queued', step=run['step']+1, videoProgress=label)
        if finished:
            answer = stages[-1]
            run['items'][0].update(done=True, text=answer['text'], originalText=answer['text'], reviewed=True, model=answer['model'])
        progress({'percent': round(100*completed/len(stages)), 'completed': completed, 'total': len(stages), 'label': label})
        checkpoint({'runId': key, 'completed': completed})
        commit(lambda: self.save(course, key, 'media-run', run) if finished else self.enqueue(course, key, run))
        return {'runId': key, 'completed': completed, 'status': run['status']}

    async def build_script(self, course, value):
        sources = await self.h.sources({'courseId': course, 'selection': value.get('selection')}, generation=False)
        parents, ids, references = [], set(), []
        requested = value.get('parentIds', [])
        require(isinstance(requested, list) and len(requested) <= 6 and all(isinstance(k, str) for k in requested), 'INVALID_SCRIPT_INPUT')
        cards = value.get('cardIds', [])
        require(isinstance(cards, list) and len(cards) <= 20 and all(isinstance(k, str) for k in cards), 'INVALID_REVIEW_CARDS')
        if value.get('focus') == 'due':
            from backend.core import today
            ids = [r['id'] for r in self.h.repo.all(course) if r['kind'] == 'memory-card']
            catalog = await self.h.service(course).reviews.catalog({'courseId': course, 'cardIds': ids})
            cards = [r['id'] for r in catalog['cards'] if r['eligibleDate'] <= today()][:6]
            require(cards, 'NO_DUE_REVIEW_CARDS')
        for key in list(dict.fromkeys(requested+cards)):
            parent = await self.get(course, key)
            require(parent['kind'] in ('note', 'memory-card', 'template-result', 'chapter-summary', 'learning-package'), 'INVALID_SCRIPT_PARENT')
            if key in cards:
                require(parent['kind'] == 'memory-card', 'INVALID_REVIEW_CARDS')
            parents.append({'id': parent['id'], 'revision': parent['revision']})
            def refs(obj):
                if isinstance(obj, dict):
                    if obj.get('sourceId'):
                        ids.add(obj['sourceId'])
                        if obj.get('quote'):
                            references.append(obj)
                    for child in obj.values(): refs(child)
                elif isinstance(obj, list):
                    for child in obj: refs(child)
            refs(parent['content'])
        if parents:
            require(ids, 'NO_VERIFIED_NOTE_EVIDENCE')
            sources = [s for s in sources if s['id'] in ids]
            require({s['id'] for s in sources} == ids, 'STALE_SCRIPT_PARENT')
            by_id = {s['id']: s for s in sources}
            for ref in references:
                require(str(ref.get('version', ref.get('sourceVersion'))) == str(by_id[ref['sourceId']]['version'])
                        and ref['quote'] in by_id[ref['sourceId']]['quote'], 'STALE_SCRIPT_PARENT')
        require(sources, 'NO_SOURCES')
        content = make_script(sources[:6], value.get('style', 'solo'), str(value.get('title') or '课程复习'), cards)
        content.update(parents=parents, omittedSourceCount=max(0, len(sources)-6))
        return {'content': content, 'sources': sources[:6], 'paidCalls': 0}

    async def import_transcript(self, course, value):
        row = await self.get(course, value.get('id'), 'media-run'); c = row['content']
        require(c['mode'] in ('transcribe', 'video', 'video-summary') and c['status'] == 'completed' and value.get('confirmed') is True, 'TRANSCRIPT_REVIEW_REQUIRED')
        require(row['revision'] == value.get('revision') and all(p.get('reviewed') for p in c['items']), 'ARTIFACT_CONFLICT')
        processed = await self.media(course, c['mediaId'], c['mediaVersion'])
        media = await self.original(course, processed)
        operation = identifier(value.get('operationId'))
        signature = fingerprint([row['id'], row['revision']])
        if c['mode'] == 'video-summary':
            model_name = c['items'][0].get('model') or c.get('videoModel') or VIDEO_MODEL
            text = f"# {media['content']['name']} · 视频研读\n\n> 由 {model_name} 根据视频生成。\n\n"
            if c.get('question'):
                text += f"用户问题或关注点：{c['question']}\n\n"
            text += '\n\n'.join(p['text'] for p in c['items'])
            transcript = transcript_markdown(c.get('videoStages', []))
            if transcript:
                text += '\n\n## MiMo ASR 课堂转写\n\n' + transcript
            doc_title = (media['content']['name'][:154] + ' 视频研读').strip()
            origin_type = 'media-video-summary'
            precision = 'full-video'
        else:
            label = '人工核对片段转写' if c['mode'] == 'transcribe' else '人工核对采样画面说明，非完整视频转写'
            def segment_text(item):
                return item['text'] if item['text'].strip() else '（此段无转写文字）'
            text = '# '+media['content']['name']+'（'+label+'）\n\n'+'\n\n'.join(f"## {p.get('startMs', p.get('timeMs', 0))/1000:.3f} 秒\n{segment_text(p)}" for p in c['items'])
            doc_title = media['content']['name'] + ' 转写'
            origin_type = 'media-transcript' if c['mode'] == 'transcribe' else 'media-sampled-frame-notes'
            precision = 'segment' if c['mode'] == 'transcribe' else 'sampled-frame'
        library = self.h.app.state.library
        with self.p.db.transaction():
            job = library.text_import(self.p.scope(course), {'text': text, 'title': doc_title, 'chapter': str(value.get('chapter', ''))[:160],
                'idempotencyKey': 'g5-import-'+operation}, {'type': origin_type, 'mediaId': media['content']['id'], 'mediaVersion': media['revision'],
                'processingMediaId': c['mediaId'], 'processingMediaVersion': c['mediaVersion'],
                'runId': row['id'], 'runRevision': row['revision'], 'contentHash': signature, 'timestampPrecision': precision})
            payload = json.loads(self.p.db.one('SELECT input FROM jobs WHERE id=?', (job['id'],))['input'])
            doc = library.rag.document(self.p.scope(course), payload['documentId'])
        return {'job': job, 'documentId': doc['id']}

    async def dispatch(self, path, request, course):
        if not path.startswith('media-workspace/'):
            return None
        from .app import body, json_body
        operation, q = path[len('media-workspace/'):], request.query_params
        self.p.repo.require_course(self.p.scope(course))
        gets = {'workspace', 'result', 'audio', 'export'}
        if request.method != ('GET' if operation in gets else 'POST'):
            return JSONResponse({'ok': False, 'error': 'METHOD_NOT_ALLOWED'}, status_code=405)
        try:
            if operation == 'video/upload':
                mime = request.headers.get('content-type', '').split(';')[0].strip().lower()
                require(mime in ('video/mp4', 'video/webm'), 'UNSUPPORTED_VIDEO_CONTAINER')
                duration = q.get('durationMs', '')
                require(duration.isascii() and duration.isdecimal() and len(duration) <= 7
                        and 0 < int(duration) <= MAX_DURATION_MS, 'INVALID_VIDEO_DURATION')
                try:
                    raw = await body(request, MAX_VIDEO_BYTES)
                except AppError as error:
                    if error.code == 'REQUEST_TOO_LARGE':
                        raise AppError('VIDEO_TOO_LARGE_FOR_NATIVE') from None
                    raise
                await asyncio.to_thread(validate_video, raw, mime)
                file = await asyncio.to_thread(self.p.files.put, raw)
                key = str(uuid4())
                result = self.save(course, 'media:'+key, 'media', {
                    'id': key, 'courseId': course, 'version': '1', 'kind': 'video', 'mime': mime,
                    'fileHash': file['hash'], 'name': q.get('name', '课程视频')[:160], 'durationMs': int(duration),
                    'startMs': 0, 'endMs': int(duration), 'timelineOrigin': 'browser-video-metadata',
                })
            elif operation in ('upload', 'upload-original'):
                mime = request.headers.get('content-type', '').split(';')[0].strip().lower()
                require(mime == 'audio/wav' if operation == 'upload' else mime in AUDIO_ORIGINAL_MIMES, 'UNSUPPORTED_AUDIO_CONTAINER')
                raw = await body(request, MAX_ORIGINAL)
                require(raw, 'INVALID_MEDIA')
                info = await asyncio.to_thread(wav_info, raw) if operation == 'upload' else None
                file = await asyncio.to_thread(self.p.files.put, raw); key = str(uuid4())
                media = {'id': key, 'courseId': course, 'version': '1', 'kind': 'audio', 'mime': mime, 'name': str(q.get('name', '课程录音.wav'))[:160], 'fileHash': file['hash']}
                if info:
                    media.update(durationMs=info['durationMs'], startMs=0, endMs=info['durationMs'], timelineOrigin='wav-sample-count')
                else:
                    media.update(pendingConversion=True, timelineOrigin='container-pending-decoding')
                with self.p.db.transaction():
                    if q.get('originalId'):
                        require(info, 'PCM_WAV_REQUIRED')
                        original = await self.media(course, q['originalId'], q.get('originalVersion'))
                        require(original['content'].get('pendingConversion') is True, 'ORIGINAL_ALREADY_LINKED')
                        next_version = original['revision']+1
                        self.save(course, original['id'], 'media', {**original['content'], 'version': str(next_version), 'pendingConversion': False,
                            'processingMediaId': key, 'durationMs': info['durationMs'], 'startMs': 0, 'endMs': info['durationMs'], 'timelineOrigin': 'browser-decoded-pcm'})
                        media.update(originalMediaId=original['content']['id'], originalMediaVersion=next_version)
                    result = self.save(course, 'media:'+key, 'media', media)
            elif operation in gets:
                await body(request, 1024)
                if operation == 'workspace':
                    rows = self.h.repo.all(course)
                    media_service = self.h.pages.media(course)
                    video_reason = video_credentials(self.h.app.state.config)[2] if not self.h.pages.video_summarizer(course) else None
                    if not video_reason and not all(media_tools()):
                        video_reason = 'VIDEO_DECODER_NOT_CONFIGURED'
                    video_ready = video_reason is None
                    active_docs = [d for d in self.p.repo.all(self.p.scope(course), 'document') if not any(d.get(k) for k in ('archived', 'superseded', 'deleted'))]
                    docs_by_media, docs_by_run = {}, {}
                    for doc in active_docs:
                        origin = doc.get('origin') or {}
                        entry = {'id': doc['id'], 'name': doc.get('name') or doc['id']}
                        if origin.get('mediaId'):
                            docs_by_media.setdefault(origin['mediaId'], []).append(entry)
                        if origin.get('runId'):
                            docs_by_run.setdefault(origin['runId'], []).append(entry)
                    result = {'media': [r for r in rows if r['kind'] == 'media'], 'runs': [r for r in rows if r['kind'] == 'media-run'],
                        'scripts': [r for r in rows if r['kind'] == 'review-script'], 'documents': active_docs,
                        'linkedDocuments': {'byMediaId': docs_by_media, 'byRunId': docs_by_run},
                        'parents': [{'id': r['id'], 'kind': r['kind'], 'revision': r['revision']} for r in rows if r['kind'] in ('note', 'memory-card', 'template-result')],
                        'cards': [r for r in rows if r['kind'] == 'memory-card'],
                        'voices': VOICES, 'speechConfigured': bool(self.h.app.state.config.api_key or getattr(self.h.app.state, 'learning_media_factory', None)),
                        'capabilities': {'asr': bool(media_service.asr), 'tts': bool(media_service.tts),
                                         'image': bool(media_service.image_model), 'video': video_ready,
                                         'audioTranscode': bool(media_tools()[0]),
                                         'videoAudio': video_ready and bool(media_service.asr and self.h.app.state.config.api_key)},
                        'videoModel': VIDEO_MODEL, 'videoUnavailableReason': video_reason, 'videoMaxCalls': VIDEO_MAX_CALLS,
                        'videoTextModel': self.h.app.state.config.model,
                        'maxVideoDurationMs': MAX_DURATION_MS,
                        'maxAudioMs': 3600000, 'maxVideoBytes': MAX_VIDEO_BYTES, 'maxVideoFrames': 24, 'paidCalls': 0}
                else:
                    row = await self.get(course, q.get('id'))
                    if operation == 'result':
                        result = row
                    elif operation == 'audio':
                        require(row['kind'] == 'media-run', 'AUDIO_NOT_READY')
                        part = next((p for p in row['content']['items'] if p['id'] == q.get('part')), None)
                        require(part and part.get('audioHash'), 'AUDIO_NOT_READY')
                        return Response(self.p.files.read(part['audioHash']), media_type='audio/wav', headers={'Cache-Control': 'no-store'})
                    else:
                        require(row['kind'] == 'media-run' and row['content']['mode'] == 'synthesize' and row['content']['status'] == 'completed', 'AUDIO_NOT_READY')
                        script = await self.get(course, row['content']['scriptId'], 'review-script')
                        raw, timeline = await asyncio.to_thread(assemble_wav, row['content']['items'], self.p.files.read)
                        buffer = io.BytesIO()
                        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                            archive.writestr('review.wav', raw)
                            archive.writestr('script.json', json.dumps({'scriptVersion': row['content']['scriptRevision'], 'render': row['content'], 'currentScriptVersion': script['revision'], 'alignment': 'audio-segment'}, ensure_ascii=False, indent=2))
                            archive.writestr('script.md', '\n\n'.join(p['speaker']+': '+(p['text'] or f"[回忆留白 {p['endMs']-p['startMs']:.0f} ms]") for p in timeline))
                            archive.writestr('captions.srt', '\n\n'.join(f"{i+1}\n{srt_timestamp(p['startMs'])} --> {srt_timestamp(p['endMs'])}\n{p['speaker']}: {p['text']}" for i, p in enumerate(timeline) if p['text']))
                        return Response(buffer.getvalue(), media_type='application/zip', headers={'Content-Disposition': 'attachment; filename="xueya-review.zip"', 'Cache-Control': 'no-store'})
            else:
                value = await json_body(request, 1048576)
                require('courseId' not in value or value['courseId'] == course, 'COURSE_MISMATCH')
                if operation in ('prepare', 'transcribe', 'video', 'video-summary', 'synthesize'):
                    result = await self.start(course, value, operation)
                elif operation == 'audio/convert':
                    result = await self.convert_audio(course, value)
                elif operation == 'media/delete':
                    result = await self.delete_media(course, value)
                elif operation == 'run/delete':
                    result = await self.delete_runs(course, value)
                elif operation == 'cancel':
                    row = await self.get(course, value.get('id'), 'media-run')
                    require(row['content']['status'] in ('queued', 'running'), 'MEDIA_RUN_NOT_CANCELLABLE')
                    job = self.p.jobs.cancel(row['content']['jobId'], self.p.scope_user_id)
                    unpaid = job['attempts'] == 0 or (row['content']['mode'] == 'video-summary' and job['resource'] == 'cpu')
                    c = {**row['content'], 'status': 'cancelled' if unpaid else 'unknown',
                         'error': 'NOT_SENT' if unpaid and row['content']['mode'] == 'video-summary' else 'CANCELLED_CHECK_PROVIDER_OUTCOME'}
                    result = self.save(course, row['id'], 'media-run', c)
                elif operation in ('transcript/save', 'video/save'):
                    row = await self.get(course, value.get('id'), 'media-run'); c = clone(row['content'])
                    require(c['mode'] in (('transcribe',) if operation == 'transcript/save' else ('video', 'video-summary')) and c['status'] == 'completed' and row['revision'] == value.get('revision'), 'ARTIFACT_CONFLICT')
                    edits = value.get('items')
                    require(value.get('confirmed') is True and isinstance(edits, list) and len(edits) == len(c['items']), 'TRANSCRIPT_REVIEW_REQUIRED')
                    partial = operation == 'transcript/save' and value.get('autosave') is True
                    for actual, edit in zip(c['items'], edits):
                        require(isinstance(edit, dict) and edit.get('id') == actual['id']
                                and (c['mode'] != 'video' or edit.get('timeMs') == actual['timeMs'])
                                and isinstance(edit.get('text'), str) and len(edit['text'].strip()) <= 40000
                                and isinstance(edit.get('reviewed'), bool), 'TRANSCRIPT_REVIEW_REQUIRED')
                        if not partial:
                            require(edit['text'].strip() and edit['reviewed'], 'TRANSCRIPT_REVIEW_REQUIRED')
                        actual.update(text=edit['text'], reviewed=edit['reviewed'])
                    await self.media(course, c['mediaId'], c['mediaVersion'])
                    result = await self.h.pages.commit(course, row['id'], 'media-run', c, {**value, 'expectedRevision': row['revision']})
                elif operation == 'transcript/import':
                    result = await self.import_transcript(course, value)
                elif operation == 'transcript/link':
                    row = await self.get(course, value.get('id'), 'media-run'); c = row['content']
                    require(row['revision'] == value.get('revision') and c['mode'] in ('transcribe', 'video', 'video-summary') and c['status'] == 'completed'
                            and all(p.get('reviewed') for p in c['items']) and value.get('confirmed') is True, 'TRANSCRIPT_REVIEW_REQUIRED')
                    original = await self.original(course, await self.media(course, c['mediaId'], c['mediaVersion']))
                    scope = self.p.scope(course)
                    doc = self.h.app.state.rag.document(scope, value.get('documentId'), active=True)
                    origin = doc.get('origin', {})
                    require(doc.get('activeArtifact') and origin.get('runId') == row['id'] and origin.get('runRevision') == row['revision'], 'TRANSCRIPT_DOCUMENT_MISMATCH')
                    with self.p.db.transaction():
                        for i, part in enumerate(c['items']):
                            key = 'library-link-'+fingerprint([doc['id'], doc.get('contentRevision'), i])[:40]
                            duration = original['content'].get('durationMs', 0)
                            link = {'kind': 'library-media-link', 'documentId': doc['id'], 'documentVersion': doc['version'], 'documentContentRevision': doc.get('contentRevision'),
                                    'mediaId': original['content']['id'], 'mediaVersion': original['revision'], 'location': {'startMs': part.get('startMs', part.get('timeMs', 0)), 'endMs': part.get('endMs', min(part.get('timeMs', 0)+1, duration))}, 'confirmedByUser': True}
                            if not self.p.repo.read(scope, 'artifact', key):
                                self.p.repo.put(scope, 'artifact', key, link, 0)
                    result = {'linkedSegments': len(c['items']), 'documentId': doc['id']}
                elif operation == 'script/draft':
                    result = await self.build_script(course, value)
                elif operation == 'script/save':
                    require(value.get('confirmed') is True, 'SCRIPT_REVIEW_REQUIRED')
                    previous = await self.h.repo.get(course, identifier(value.get('id')))
                    require(not previous or previous['kind'] == 'review-script', 'ARTIFACT_KIND_CONFLICT')
                    sources = await self.h.sources({'courseId': course}, generation=False)
                    content = validate_script(value.get('content'), sources)
                    for parent in content.get('parents', []):
                        current = await self.get(course, parent['id'])
                        require(current['revision'] == parent['revision'], 'STALE_SCRIPT_PARENT')
                    for card in content.get('cardIds', []):
                        await self.get(course, card, 'memory-card')
                    result = await self.h.pages.commit(course, identifier(value.get('id')), 'review-script', content, value)
                elif operation == 'video/register':
                    media = await self.media(course, value.get('mediaId'), value.get('mediaVersion'))
                    require(media['content']['kind'] == 'video' and value.get('confirmed') is True, 'INVALID_VIDEO_SAMPLING')
                    duration = media['content'].get('durationMs')
                    frames = value.get('frames'); start, end = value.get('startMs'), value.get('endMs')
                    require(type(duration) in (int, float) and math.isfinite(duration) and type(start) in (int, float) and type(end) in (int, float)
                            and 0 <= start < end <= duration <= 1800000 and isinstance(frames, list) and 1 <= len(frames) <= 24, 'INVALID_VIDEO_SAMPLING')
                    times = []
                    for frame in frames:
                        require(isinstance(frame, dict), 'INVALID_VIDEO_FRAME')
                        m = await self.media(course, frame.get('id'), frame.get('version'))
                        require(m['content']['kind'] == 'image' and type(frame.get('timeMs')) in (int, float) and math.isfinite(frame['timeMs']) and start <= frame['timeMs'] < end, 'INVALID_FRAME_TIME')
                        times.append(frame['timeMs'])
                    require(times == sorted(set(times)), 'INVALID_FRAME_TIME')
                    result = await self.h.pages.commit(course, media['id'], 'media', {**media['content'], 'version': str(media['revision']+1),
                        'frames': frames, 'sampleRange': {'startMs': start, 'endMs': end}, 'coverage': 'sampled-frames-only', 'timelineOrigin': 'browser-sampled'}, {**value, 'expectedRevision': media['revision']})
                else:
                    raise AppError('NOT_FOUND')
            return JSONResponse({'ok': True, 'result': result})
        except (AppError, DomainError) as error:
            return JSONResponse({'ok': False, 'error': error.code}, status_code=400)
