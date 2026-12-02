"""Keep recognized words even when the aligner's 80ms grid gives zero duration."""
def core_words(items,start,end):
    return [{**w,'start':max(start,w['start']),'end':min(end,w['end']),'zero_duration':w['end']==w['start']}
            for w in items if start<=(w['start']+w['end'])/2<end and w['end']>=w['start']]
