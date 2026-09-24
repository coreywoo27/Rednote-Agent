import json

from xhs_corpus.crawler import Crawler
from xhs_corpus.export import export_corpus
from xhs_corpus.parser import parse_comment_obj
from xhs_corpus.store import Store
from xhs_corpus.links import NoteRef


def obj(cid, content='有效文字', parent=None, target=None, **extra):
    return parse_comment_obj({'id': cid, 'content': content, 'reply_to_comment_id': target, **extra}, 'n', parent)


def test_store_filters_and_strips_inline_raw(tmp_path):
    s = Store(tmp_path / 'db')
    roots = [obj('root', sub_comments=[{'content': '@秘密'}]), obj('bad', '@用户'), obj('wide', '你好＠用户')]
    assert s.insert_comments(roots) == 1
    replies = [
        obj('good', parent='root', target='root'),
        obj('target_only', parent='root', target_comment={'id': 'root'}),
        obj('mention', '@用户你好', 'root', 'root'),
        obj('fullwidth', '你好＠用户', 'root', 'root'),
        obj('unknown', parent='root'),
        obj('nested', parent='root', target='good'),
        obj('conflict', parent='root', target='root', target_comment={'id': 'good'}),
        obj('orphan', parent='bad', target='bad'),
        obj('root', parent='root', target='root'),
    ]
    assert s.insert_comments(replies) == 2
    assert 'sub_comments' not in json.loads(s.conn.execute("SELECT raw FROM comments WHERE comment_id='root'").fetchone()[0])
    other_note = obj('cross_note', parent='root', target='root')
    other_note.note_id = 'other'
    assert s.insert_comments([other_note]) == 0
    s.close()


def test_export_legacy_rows(tmp_path):
    db, out = tmp_path / 'db', tmp_path / 'out'
    s = Store(db)
    s.insert_comments([obj('root')])
    for cid, content, target, raw in [
        ('good', '合格回复', 'root', {}),
        ('at', '@用户回复', 'root', {}),
        ('missing', '没有目标', None, {}),
        ('nested', '回复他人', 'good', {}),
        ('conflict', '冲突目标', 'root', {'target_comment': {'id': 'good'}}),
    ]:
        s.conn.execute('INSERT INTO comments(comment_id,note_id,parent_id,reply_to_comment_id,content,raw,crawled_at) VALUES(?,?,?,?,?,?,?)',
                       (cid, 'n', 'root', target, content, json.dumps(raw), 'now'))
    s.conn.commit()
    stats = export_corpus(db, out)
    assert stats['written'] == 1
    assert stats['at_symbol'] == 1
    assert stats['unconfirmed_reply'] == 3
    s.conn.execute("UPDATE comments SET content='@根评论' WHERE comment_id='root'")
    s.conn.commit()
    assert export_corpus(db, out)['written'] == 0
    s.close()


def test_crawler_keeps_paging_filtered_replies(tmp_path):
    class Client:
        calls = 0
        def get_top_comments(self, *args):
            return {'data': {'comments': [
                {'id': 'bad', 'content': '@用户', 'sub_comment_count': 3},
                {'id': 'root', 'content': '正常问题', 'sub_comment_count': 3},
            ]}}
        def get_sub_comments(self, note, root, token, cursor):
            assert root == 'root'
            self.calls += 1
            return {'data': {'comments': [{'id': str(self.calls), 'content': '@用户' if self.calls < 3 else '有效回复', 'target_comment': {'id': root}}],
                             'cursor': str(self.calls), 'has_more': self.calls < 3}}
    s = Store(tmp_path / 'db')
    s.upsert_note(NoteRef(raw='n', note_id='n'))
    client = Client()
    Crawler(s, client, None)._crawl_note(s.pending_notes()[0])
    assert client.calls == 3
    assert s.count_comments() == 2
    s.close()


def test_har_import_counts_only_accepted_pairs(tmp_path):
    from run_training import LimitedStore, import_har
    payload = {'success': True, 'data': {'comments': [
        {'id': 'root', 'content': '正常问题', 'sub_comments': [
            {'id': 'good', 'content': '合格回答', 'target_comment': {'id': 'root'}},
            {'id': 'at', 'content': '@用户回答', 'target_comment': {'id': 'root'}},
            {'id': 'nested', 'content': '回复别人', 'target_comment': {'id': 'good'}},
            {'id': 'unknown', 'content': '不知回复谁'},
        ]},
        {'id': 'badroot', 'content': '@原评论', 'sub_comments': [
            {'id': 'badchild', 'content': '不能采集', 'target_comment': {'id': 'badroot'}}
        ]},
    ]}}
    har = tmp_path / 'input.har'
    har.write_text(json.dumps({'log': {'entries': [{
        'request': {'method': 'GET', 'url': 'https://webapi.rednote.com/api/sns/web/v2/comment/page?note_id=n'},
        'response': {'status': 200, 'content': {'text': json.dumps(payload)}}
    }]}}))
    s = LimitedStore(tmp_path / 'db', tmp_path / 'out', 10)
    try:
        import_har([har], s)
        assert s.written == 1
        assert s.count_comments() == 2
    finally:
        s.close()
