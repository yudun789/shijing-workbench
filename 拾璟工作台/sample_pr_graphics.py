"""Read the versioned graphics payloads used by Premiere sample projects."""
import math
import struct


class Payload:
    def __init__(self, data):
        if data[8:12] != b'\x44\x33\x22\x11':
            raise ValueError('无法识别图形载荷版本')
        self.data = data
        root = self.table(self.pointer(12))
        self.fields = self.table(self.pointer(root[0]))

    def number(self, fmt, offset):
        if offset < 0:
            raise ValueError('负偏移')
        return struct.unpack_from('<' + fmt, self.data, offset)[0]

    def pointer(self, field):
        return field + self.number('I', field)

    def table(self, start):
        index = start - self.number('i', start)
        size = self.number('H', index)
        if size < 4 or size % 2 or size > 512:
            raise ValueError('无法识别字段表')
        fields = {}
        for offset in range(4, size, 2):
            delta = self.number('H', index + offset)
            if delta:
                fields[(offset - 4) // 2] = start + delta
        return fields

    def vector(self, field):
        start = self.pointer(field)
        count = self.number('I', start)
        if count > (len(self.data) - start - 4) // 4:
            raise ValueError('无效数组长度')
        return [start + 4 + i * 4 for i in range(count)]

    def string(self, field):
        start = self.pointer(field)
        length = self.number('I', start)
        if start + 4 + length > len(self.data):
            raise ValueError('文本不完整')
        return self.data[start + 4:start + 4 + length].decode('utf-8')

    def color(self, field):
        channels = self.table(self.pointer(field))
        if all(k in channels for k in range(3)):
            return '#' + bytes(self.number('B', channels[i]) for i in range(3)).hex().upper()

    def real(self, pos):
        value = self.number('f', pos)
        if not math.isfinite(value):
            raise ValueError('无效数值')
        return round(value, 5)


def text_style(data):
    doc = Payload(data)
    fonts = [doc.string(pos) for pos in doc.vector(doc.fields[1])] if 1 in doc.fields else []
    runs = []
    for pos in doc.vector(doc.fields[0]):
        row = doc.table(doc.pointer(pos))
        style = doc.table(doc.pointer(row[1]))
        run = {'text': doc.string(row[0])}
        if len(fonts) == 1:
            run['font'] = fonts[0]
        if 1 in style:
            run['size'] = doc.real(style[1])
        if 2 in style:
            run['color'] = doc.color(style[2])
        runs.append(run)
    return {'font_table': fonts, 'runs': runs}


def shape_path(data):
    version, count = struct.unpack_from('<II', data)
    if version != 2 or len(data) != 8 + count * 28 + 1 or not count:
        raise ValueError('无法识别路径版本')
    vertices = []
    for i in range(count):
        x, y, ix, iy, ox, oy = struct.unpack_from('<6f', data, 12 + 28 * i)
        if not all(map(math.isfinite, (x, y, ix, iy, ox, oy))):
            raise ValueError('无效路径坐标')
        vertices.append({'point': [x, y], 'handles': [[ix, iy], [ox, oy]]})
    return {'vertices': vertices, 'closed': bool(data[-1])}


def shape_appearance(data):
    doc = Payload(data)
    result = {}
    for key, field in [('width', 24), ('height', 25)]:
        if field in doc.fields:
            result[key] = doc.real(doc.fields[field])
    if 26 in doc.fields:
        result['corner_radii'] = [doc.real(pos) for pos in doc.vector(doc.fields[26])]
    if 0 in doc.fields:
        result['fill_color'] = doc.color(doc.fields[0])
    if 20 in doc.fields:
        gradient = doc.table(doc.pointer(doc.fields[20]))
        stops = []
        if 6 in gradient:
            for pos in doc.vector(gradient[6]):
                stop = doc.table(doc.pointer(pos))
                if 0 in stop:
                    stops.append(doc.color(stop[0]))
        if stops:
            result['gradient_colors'] = stops
    return result
